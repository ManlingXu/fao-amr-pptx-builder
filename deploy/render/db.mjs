import {createHash} from 'node:crypto';
import pg from 'pg';

// Application-owned statements in the quota router use D1 placeholders and
// SQLite's numeric truth values. No user-supplied text is used as SQL.
function prepareSQL(source) {
  let parameters = 0;
  const text = source
    .replace(/SUM\(\s*((?:visitor_id|network_id)\s*=\s*\?)\s*\)/gi, 'COUNT(*) FILTER (WHERE $1)')
    .replace(/'(?:[^']|'')*'|"(?:""|[^"])*"|\?/g, token =>
      token === '?' ? '$' + (++parameters) : token);
  return {text, parameters, reservation: /^\s*INSERT\s+INTO\s+ppt_live_turns\b/i.test(text)};
}

function connectionOptions(connectionString, ssl) {
  try {
    const address = new URL(connectionString);
    if (!['postgres:', 'postgresql:'].includes(address.protocol) || !address.hostname) throw Error();
  } catch {
    throw new Error('A PostgreSQL connection URL is required.');
  }
  return {
    connectionString, ...(ssl === undefined ? {} : {ssl}),
    max: 4, idleTimeoutMillis: 20000, connectionTimeoutMillis: 8000,
    statement_timeout: 15000, application_name: 'ppt-builder-live'
  };
}

export function createDatabase({connectionString, ssl} = {}) {
  const pool = new pg.Pool(connectionOptions(connectionString, ssl));
  // The driver removes failed idle connections. Listen without exposing driver
  // messages, which may include the host, login, failing row, or statement.
  pool.on('error', () => {});

  async function transaction(work) {
    let client;
    let discard = false;
    try {
      client = await pool.connect();
      await client.query('BEGIN ISOLATION LEVEL READ COMMITTED READ WRITE');
      const result = await work(client);
      await client.query('COMMIT');
      return result;
    } catch {
      if (client) {
        try { await client.query('ROLLBACK'); }
        catch { discard = true; }
      }
      throw new Error('The presentation quota database transaction could not be completed.');
    } finally {
      client?.release(discard);
    }
  }

  async function execute(query, args) {
    if (args.length !== query.parameters) throw new Error('The database statement has an invalid parameter count.');
    if (query.reservation) {
      return transaction(async client => {
        // Two distinct commands are important. After acquiring this grant's
        // lock, READ COMMITTED gives the INSERT a fresh view of prior claims.
        await client.query('SELECT pg_advisory_xact_lock(1701999476, hashtext($1))', [args[0]]);
        return client.query(query.text, args);
      });
    }
    try { return await pool.query(query.text, args); }
    catch { throw new Error('The presentation quota database request could not be completed.'); }
  }

  function statement(query, args = []) {
    return {
      bind(...values) { return statement(query, values); },
      async first(column) {
        const {rows} = await execute(query, args);
        if (!rows.length) return null;
        return column === undefined ? rows[0] : rows[0][column];
      },
      async run() {
        const result = await execute(query, args);
        return {success: true, results: result.rows, meta: {changes: result.rowCount ?? 0}};
      }
    };
  }

  return {
    prepare(sql) { return statement(prepareSQL(sql)); },
    async migrate(sql) {
      if (typeof sql !== 'string' || !sql.trim()) throw new Error('The presentation database migration is empty.');
      const digest = createHash('sha256').update(sql).digest('hex');
      const parts = sql.split(/^\s*--> statement-breakpoint\s*$/m).map(part => part.trim()).filter(Boolean);
      await transaction(async client => {
        // Serializes booting instances, and rolls back the ledger and all schema
        // changes together if any statement fails. DDL is shipped with the app.
        await client.query('SELECT pg_advisory_xact_lock(1701999477, 0)');
        await client.query('CREATE TABLE IF NOT EXISTS ppt_schema_migrations (digest TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())');
        const seen = await client.query('SELECT 1 FROM ppt_schema_migrations WHERE digest=$1', [digest]);
        if (seen.rowCount) return;
        for (const part of parts) await client.query(part);
        await client.query('INSERT INTO ppt_schema_migrations (digest) VALUES ($1)', [digest]);
      });
    },
    async close() {
      try { await pool.end(); }
      catch { throw new Error('The presentation quota database connection could not be closed.'); }
    }
  };
}
