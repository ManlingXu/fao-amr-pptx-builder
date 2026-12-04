import {createHmac, timingSafeEqual} from 'node:crypto';
import pg from 'pg';

// The reviewed, closed predecessor includes four unknown-usage reservations.
export const predecessor = '538146546a63f248072a9662f66375b27cec04ba25e7bd3ca40ed2a68e911fc3';
const carriedCalls = 180, carriedMetered = 1276364850, carriedHeld = 1690000000;
const cap = 5000000000, maxCalls = 240;
export const reservation = 160000 * 5000 + 1800 * 10000;
let pool;

export function measuredCost(row) {
  const values = [row.input,row.cached,row.output,row.write30,row.write12];
  if (!values.every(x => Number.isSafeInteger(x) && x >= 0) || row.input > 160000 ||
      row.output > 1800 || row.cached + row.write30 + row.write12 > row.input) {
    throw new Error('Invalid receipt');
  }
  return (row.input-row.cached-row.write30-row.write12)*2000 + row.cached*100 +
    row.write30*2500 + row.write12*5000 + row.output*10000;
}

export function remaining(count, charged, held) {
  return {calls:carriedCalls+count,meteredNanousd:carriedMetered+charged,
    heldNanousd:carriedHeld+held,remainingNanousd:cap-carriedMetered-carriedHeld-charged-held};
}

export async function transact(client, msg) {
  await client.query('BEGIN');
  try {
    let result={ok:true};
    // Serialization applies across concurrent requests, boots and both public host instances during deploy.
    await client.query("SELECT pg_advisory_xact_lock(75200305210001)");
    const pin=await client.query('SELECT predecessor FROM amr_leadership_grant_v1 WHERE id=1');
    if (pin.rows[0]?.predecessor!==predecessor) throw new Error('Missing reviewed grant');
    if (msg.operation==='reserve' || msg.operation==='audit') {
      const {rows:[row]}=await client.query('SELECT count(*) AS calls,coalesce(sum(cost),0) AS metered,count(*) FILTER (WHERE cost IS NULL) AS pending FROM amr_leadership_calls_v1');
      result={...result,...remaining(Number(row.calls),Number(row.metered),Number(row.pending)*reservation)};
      if (msg.operation==='reserve') {
        if (result.calls>=maxCalls || result.remainingNanousd<reservation) throw new Error('Closed allowance');
        await client.query('INSERT INTO amr_leadership_calls_v1(call_id) VALUES ($1)',[msg.call]);
      }
    } else if (msg.operation==='settle') {
      const cost=measuredCost(msg);
      const settled=await client.query('UPDATE amr_leadership_calls_v1 SET cost=$2 WHERE call_id=$1 AND (cost IS NULL OR cost=$2)',[msg.call,cost]);
      if (settled.rowCount!==1) throw new Error('Unmatched receipt');
    } else throw new Error('Unknown operation');
    await client.query('COMMIT');
    return result;
  } catch (e) {
    await client.query('ROLLBACK');
    throw e;
  }
}

// Only keyed network/session digests reach this short-lived table. Accepted
// events have global bounds, so rejected traffic cannot grow the live row set.
const windowSeconds = 600;
const writeLimits = {
  open: {global:60, network:8, session:8},
  write: {global:180, network:36, session:12},
};

export async function admitBrowserWrite(client, {kind, network, session}) {
  const limits = writeLimits[kind];
  if (!limits || !network || (kind === 'write' && !session)) throw new Error('Missing traffic identity');
  await client.query('BEGIN');
  try {
    // Independent of the financial transaction lock. Serialize all instances
    // through cleanup, counting and insertion, including first use after deploy.
    await client.query('SELECT pg_advisory_xact_lock(75200305210002)');
    await client.query('CREATE TABLE IF NOT EXISTS amr_public_traffic_v1 (seen_at bigint NOT NULL, kind text NOT NULL, network_key text NOT NULL, session_key text)');
    const {rows:[clock]} = await client.query('SELECT floor(extract(epoch from clock_timestamp()))::bigint AS seconds');
    const now = Number(clock.seconds);
    await client.query('DELETE FROM amr_public_traffic_v1 WHERE seen_at <= $1',[now-windowSeconds]);
    const {rows:[counts]} = await client.query(
      'SELECT count(*) AS total, count(*) FILTER (WHERE network_key=$2) AS network, count(*) FILTER (WHERE session_key=$3) AS session FROM amr_public_traffic_v1 WHERE kind=$1',
      [kind,network,session]);
    const allowed = Number(counts.total)<limits.global && Number(counts.network)<limits.network && Number(counts.session)<limits.session;
    if (allowed) {
      await client.query('INSERT INTO amr_public_traffic_v1 (seen_at,kind,network_key,session_key) VALUES ($1,$2,$3,$4)',
        [now,kind,network,session]);
    }
    await client.query('COMMIT');
    return allowed;
  } catch (error) {
    await client.query('ROLLBACK');
    throw error;
  }
}

function databasePool() {
  if (!process.env.DATABASE_URL) throw new Error('Missing database');
  if (!pool) {
    pool = new pg.Pool({connectionString:process.env.DATABASE_URL,max:3,connectionTimeoutMillis:7000,
      idleTimeoutMillis:10000,statement_timeout:9000,application_name:'amr_leadership_budget'});
    pool.on('error',()=>{});
  }
  return pool;
}

export async function checkBrowserWrite(identity) {
  const database = databasePool();
  // Bound waiting public writes when the shared database pool is busy.
  if (database.waitingCount >= 3) throw new Error('Traffic store busy');
  const client = await database.connect();
  try { return await admitBrowserWrite(client,identity); }
  finally { client.release(); }
}

function reply(res,code,value) {
  res.writeHead(code,{'content-type':'application/json','cache-control':'private, no-store'});
  res.end(JSON.stringify(value));
}

export async function handleLeadershipBudget(req,res) {
  const token=process.env.PPT_LEADERSHIP_GATEWAY_TOKEN, ts=req.headers['x-amr-time'], sig=req.headers['x-amr-signature'];
  if (!token || token.length<32 || !/^\d{10}$/.test(ts||'') ||
      Math.abs(Date.now()/1000-Number(ts))>90 || !/^[0-9a-f]{64}$/.test(sig||''))
    return reply(res,403,{ok:false});
  let bytes=0;
  const chunks=[];
  for await (const chunk of req) {
    bytes+=chunk.length;
    if (bytes>1024) return reply(res,413,{ok:false});
    chunks.push(chunk);
  }
  const body=Buffer.concat(chunks);
  const mac=createHmac('sha256',token).update('amr-leadership-v1\n'+ts+'\n').update(body).digest();
  if (!timingSafeEqual(mac,Buffer.from(sig,'hex'))) return reply(res,403,{ok:false});
  let client;
  try {
    const msg=JSON.parse(body);
    if (!msg || !['audit','reserve','settle'].includes(msg.operation) ||
        (['reserve','settle'].includes(msg.operation) && !/^[0-9a-f]{48}$/.test(msg.call||''))) return reply(res,400,{ok:false});
    if (!process.env.DATABASE_URL) return reply(res,503,{ok:false});
    client=await databasePool().connect();
    return reply(res,200,await transact(client,msg));
  } catch {
    return reply(res,409,{ok:false});
  } finally { client?.release(); }
}
