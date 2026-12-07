import { test } from 'node:test';
import assert from 'node:assert/strict';
import { archiveExpired, seconds } from './cleanup.mjs';

test('configuration defaults and validation prevent accidental zero retention', () => {
  assert.equal(seconds(undefined, 900), 900);
  assert.equal(seconds('3600', 900), 3600);
  for (const value of ['0', '-1', '', '15m', '1.5', '900 OR *', '315360001']) {
    assert.throws(() => seconds(value, 900));
  }
});

test('cleanup targets only application indices and strictly older event timestamps', async () => {
  const deleted = await archiveExpired('http://elastic', 900, async (url, options) => {
    assert.equal(url, 'http://elastic/paymentagent-logs-*/_delete_by_query?conflicts=proceed&refresh=true&timeout=30s');
    assert.equal(options.method, 'POST');
    assert.deepEqual(JSON.parse(options.body), { query: { range: { '@timestamp': { lt: 'now-900s' } } } });
    return { ok: true, json: async () => ({ deleted: 3, failures: [], version_conflicts: 0 }) };
  });
  assert.equal(deleted, 3);
});

test('HTTP errors, partial deletion and conflicts are failures, not successful archival', async () => {
  await assert.rejects(archiveExpired('http://elastic', 900, async () => ({ ok: false, status: 503 })));
  for (const result of [{ timed_out: true }, { failures: [{}] }, { version_conflicts: 1 }]) {
    await assert.rejects(archiveExpired('http://elastic', 900, async () => ({ ok: true, json: async () => result })));
  }
});
