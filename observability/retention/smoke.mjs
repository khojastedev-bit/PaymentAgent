// Run inside the Compose network while log-retention is running.
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { setTimeout as delay } from 'node:timers/promises';
const endpoint = 'http://elasticsearch:9200';
const fixtures = [];
async function api(path, method = 'GET', body) {
  const response = await fetch(endpoint + path, {
    method, headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(10000),
  });
  if (!response.ok && response.status !== 404) throw new Error(`HTTP ${response.status}`);
  return response.json();
}
try {
  const policy = await api('/_ilm/policy/paymentagent-logs');
  assert.equal(policy['paymentagent-logs'].policy.phases.delete.min_age, '900s');
  for (const age of [1200, 60]) {
    const id = 'retention-smoke-' + randomUUID();
    const result = await api('/paymentagent-logs/_doc/' + id + '?refresh=true', 'POST', {
      '@timestamp': new Date(Date.now() - age * 1000).toISOString(), message: 'Retention smoke fixture',
    });
    fixtures.push('/' + result._index + '/_doc/' + id);
  }
  const deadline = Date.now() + 70000;
  while ((await api(fixtures[0])).found && Date.now() < deadline) await delay(1000);
  assert.equal((await api(fixtures[0])).found, false, 'Expired event was not removed by the periodic worker');
  assert.equal((await api(fixtures[1])).found, true, 'Recent event must survive cleanup');
  console.log('PASS periodic retention: expired event deleted, recent event retained, ILM set to 900s');
} finally {
  for (const path of fixtures) await api(path, 'DELETE');
}
