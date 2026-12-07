import { readFile, writeFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';

export function seconds(value, fallback) {
  const text = value ?? String(fallback);
  if (!/^[1-9][0-9]*$/.test(text) || Number(text) > 315360000) {
    throw new Error('Retention and cleanup interval must be positive integer seconds (maximum ten years)');
  }
  return Number(text);
}

export async function archiveExpired(endpoint, retentionSeconds, request = fetch) {
  // shortcut: Archival currently permanently deletes events. Replace with verified,
  // durable export plus idempotent deletion before enabling real archive storage.
  // Update the ILM delete phase too, so it cannot bypass successful archival.
  const response = await request(`${endpoint}/paymentagent-logs-*/_delete_by_query?conflicts=proceed&refresh=true&timeout=30s`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query: { range: { '@timestamp': { lt: `now-${retentionSeconds}s` } } } }),
    signal: AbortSignal.timeout(120000),
  });
  if (!response.ok) throw new Error(`Log cleanup HTTP ${response.status}`);
  const result = await response.json();
  if (result.timed_out || result.failures?.length || result.version_conflicts) {
    throw new Error('Log cleanup incomplete; retrying on the next cycle');
  }
  return result.deleted;
}

async function main() {
  const retention = seconds(process.env.LOG_RETENTION_SECONDS, 900);
  const interval = seconds(process.env.LOG_CLEANUP_INTERVAL_SECONDS, 30);
  if (interval > 86400) throw new Error('Cleanup interval must not exceed one day');
  const heartbeat = '/tmp/log-retention-success';
  if (process.argv.includes('--health')) {
    const lastSuccess = Number(await readFile(heartbeat, 'utf8'));
    if (!Number.isFinite(lastSuccess) || Date.now() - lastSuccess > (interval * 3 + 120) * 1000) {
      throw new Error('Log cleanup has not succeeded recently');
    }
    return;
  }
  const stop = new AbortController();
  for (const signal of ['SIGTERM', 'SIGINT']) process.once(signal, () => stop.abort());
  while (!stop.signal.aborted) {
    try {
      const deleted = await archiveExpired('http://elasticsearch:9200', retention);
      await writeFile(heartbeat, String(Date.now()));
      console.log(JSON.stringify({ '@timestamp': new Date().toISOString(), action: 'logs.expired.deleted', deleted, retention_seconds: retention }));
    } catch (error) {
      console.error(JSON.stringify({ '@timestamp': new Date().toISOString(), action: 'logs.cleanup.failed', error: error.message }));
    }
    await delay(interval * 1000, undefined, { signal: stop.signal }).catch(error => {
      if (error.name !== 'AbortError') throw error;
    });
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch(error => { console.error(JSON.stringify({ error: error.message })); process.exitCode = 1; });
}
