import assert from 'node:assert/strict';
import test from 'node:test';
import {measuredCost, remaining, reservation} from './leadership-budget.mjs';

test('closed predecessor includes uncertain usage; worst case cannot exceed the remaining allowance',()=>{
  assert.deepEqual(remaining(0,0,0),{calls:180,meteredNanousd:1276364850,heldNanousd:1690000000,remainingNanousd:2033635150});
  assert.equal(remaining(2,0,2*reservation).remainingNanousd,397635150);
  assert(remaining(2,0,2*reservation).remainingNanousd < reservation);
});

test('verified disjoint cache categories use their own prices and never exceed the bound',()=>{
  const counts={input:100,cached:5,output:12,write30:10,write12:20};
  assert.equal(measuredCost(counts),375500);
  assert.equal(measuredCost({input:160000,cached:0,output:1800,write30:0,write12:160000}),reservation);
  for (const bad of [{input:30},{cached:-1},{write12:120},{output:1801},{output:1.9}]) {
    assert.throws(()=>measuredCost({...counts,...bad}));
  }
});