import {DatabaseSync} from 'node:sqlite';

// Exercise the actual table definitions, parameterized reads, writes and
// rollback on an isolated database. Supply Postgres's clock and lock primitives.
export function testStore(t) {
  const db = new DatabaseSync(':memory:');
  t.after(() => db.close());
  const store = {db, seconds:2_000_000_000, async query(sql,args=[]) {
    if (sql.startsWith('SELECT pg_advisory_xact_lock(')) return {rows:[]};
    if (sql.includes('clock_timestamp()')) return {rows:[{seconds:store.seconds}]};
    const statement = db.prepare(sql);
    const params = Object.fromEntries(args.map((value,i) => ['$'+(i+1),value]));
    if (statement.columns().length) return {rows:statement.all(params)};
    return {rowCount:statement.run(params).changes};
  }};
  return store;
}
