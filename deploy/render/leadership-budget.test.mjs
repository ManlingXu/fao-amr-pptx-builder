import assert from 'node:assert/strict';
import test from 'node:test';
import {admitBrowserWrite, measuredCost, predecessor, remaining, reservation, transact} from './leadership-budget.mjs';
import {testStore} from './leadership-test-store.mjs';

test('closed predecessor includes uncertain usage; worst case cannot exceed the remaining allowance',()=>{
  assert.deepEqual(remaining(0,0,0),{calls:180,meteredNanousd:1276364850,heldNanousd:1690000000,remainingNanousd:2033635150});
  assert.equal(remaining(2,0,2*reservation).remainingNanousd,397635150);
  assert(remaining(2,0,2*reservation).remainingNanousd < reservation);
});

test('only an existing grant can pay, holding unknown calls across repeated reservations, settlements and a later date',async t=>{
  const store = testStore(t);
  for (const operation of ['initialize','reserve','audit']) {
    await assert.rejects(transact(store,{operation,predecessor,call:'a'}));
  }
  store.db.exec('CREATE TABLE amr_leadership_grant_v1 (id integer primary key, predecessor text not null); CREATE TABLE amr_leadership_calls_v1 (call_id text primary key,cost bigint)');
  store.db.prepare('INSERT INTO amr_leadership_grant_v1 VALUES (1,?)').run(predecessor);
  await assert.rejects(transact(store,{operation:'initialize',predecessor}));
  const initial = await transact(store,{operation:'audit'});
  const oldExpiry = process.env.PPT_LEADERSHIP_EXPIRES_AT;
  process.env.PPT_LEADERSHIP_EXPIRES_AT='2000-01-01T00:00:00Z';
  t.after(()=>{
    if (oldExpiry === undefined) delete process.env.PPT_LEADERSHIP_EXPIRES_AT;
    else process.env.PPT_LEADERSHIP_EXPIRES_AT=oldExpiry;
  });
  const reserve = call => transact(store,{operation:'reserve',call});
  await reserve('a');
  await assert.rejects(reserve('a'));
  await reserve('b');
  await assert.rejects(reserve('c'),/Closed allowance/);
  const receipt = {operation:'settle',call:'a',input:100,cached:0,output:1,write30:0,write12:0};
  await transact(store,receipt);
  await transact(store,receipt);
  await assert.rejects(transact(store,{...receipt,input:99}));
  await reserve('c');
  const after = await transact(store,{operation:'audit'});
  assert.equal(after.calls,initial.calls+3);
  assert.equal(after.heldNanousd,initial.heldNanousd+2*reservation);
  assert.equal(after.meteredNanousd,initial.meteredNanousd+measuredCost(receipt));
  for (const call of ['b','c']) await transact(store,{...receipt,call});
  const add=store.db.prepare('INSERT INTO amr_leadership_calls_v1 (call_id,cost) VALUES (?,0)');
  for (let i=after.calls;i<240;i++) add.run('fixture-'+i);
  assert.equal((await transact(store,{operation:'audit'})).calls,240);
  await assert.rejects(reserve('d'),/Closed allowance/);
  store.db.prepare('UPDATE amr_leadership_grant_v1 SET predecessor=?').run('different');
  await assert.rejects(reserve('d'),/Missing reviewed grant/);
});

test('rolling session admission is shared across instances, recovers after ten minutes and bounds stored rows',async t=>{
  const store = testStore(t);
  for (let i=0;i<60;i++) assert.equal(await admitBrowserWrite(store,{kind:'open',network:'network-'+i,session:null}),true);
  assert.equal(await admitBrowserWrite(store,{kind:'open',network:'fresh',session:null}),false);
  assert.equal(store.db.prepare('SELECT count(*) AS n FROM amr_public_traffic_v1').get().n,60);
  store.seconds+=599;
  assert.equal(await admitBrowserWrite(store,{kind:'open',network:'fresh',session:null}),false);
  store.seconds++;
  assert.equal(await admitBrowserWrite(store,{kind:'open',network:'fresh',session:null}),true);
  assert.equal(store.db.prepare('SELECT count(*) AS n FROM amr_public_traffic_v1').get().n,1);
});

test('verified disjoint cache categories use their own prices and never exceed the bound',()=>{
  const counts={input:100,cached:5,output:12,write30:10,write12:20};
  assert.equal(measuredCost(counts),375500);
  assert.equal(measuredCost({input:160000,cached:0,output:1800,write30:0,write12:160000}),reservation);
  for (const bad of [{input:30},{cached:-1},{write12:120},{output:1801},{output:1.9}]) {
    assert.throws(()=>measuredCost({...counts,...bad}));
  }
});
