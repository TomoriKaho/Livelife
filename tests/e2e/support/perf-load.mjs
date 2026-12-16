// Dependency-free load probe: sequential baseline plus stepped concurrency.
// Usage: node perf-load.mjs [baseUrl] [outFile]
import { writeFileSync } from 'node:fs';

const base = process.argv[2] ?? 'http://127.0.0.1:8000';
const out = process.argv[3] ?? null;

async function hit(path) {
  const started = process.hrtime.bigint();
  let status = 0, bytes = 0, error = null;
  try {
    const response = await fetch(base + path, { headers: { Accept: 'application/json' } });
    const body = await response.text();
    status = response.status;
    bytes = body.length;
  } catch (cause) {
    error = String(cause?.message ?? cause);
  }
  const ms = Number(process.hrtime.bigint() - started) / 1e6;
  return { ms, status, bytes, error };
}

const pct = (values, p) => {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const index = Math.min(sorted.length - 1, Math.floor((p / 100) * sorted.length));
  return Number(sorted[index].toFixed(2));
};

const summary = rows => {
  const ok = rows.filter(row => row.status >= 200 && row.status < 400);
  const lat = ok.map(row => row.ms);
  return {
    requests: rows.length,
    ok: ok.length,
    errors: rows.length - ok.length,
    errorRate: Number((((rows.length - ok.length) / rows.length) * 100).toFixed(2)),
    statuses: [...new Set(rows.map(row => row.status))].sort((a, b) => a - b),
    sampleError: rows.find(row => row.error)?.error ?? null,
    mean: lat.length ? Number((lat.reduce((a, b) => a + b, 0) / lat.length).toFixed(2)) : null,
    p50: pct(lat, 50),
    p95: pct(lat, 95),
    p99: pct(lat, 99),
    max: lat.length ? Number(Math.max(...lat).toFixed(2)) : null,
  };
};

async function sequential(path, count) {
  const rows = [];
  for (let i = 0; i < count; i += 1) rows.push(await hit(path));
  return summary(rows);
}

async function concurrent(path, total, workers) {
  const rows = [];
  let next = 0;
  await Promise.all(Array.from({ length: workers }, async () => {
    while (next < total) {
      next += 1;
      rows.push(await hit(path));
    }
  }));
  return summary(rows);
}

// /content/calendar requires a 1-366 day window; without start/end it answers 422 instead of data.
const paths = ['/test/hello', '/content/calendar?start=2026-12-01&end=2027-01-01&limit=100'];
const result = { base, startedAt: new Date().toISOString(), perf: {}, stress: {} };

for (const path of paths) {
  for (let i = 0; i < 5; i += 1) await hit(path);
  result.perf[path] = await sequential(path, 100);
}

for (const path of paths) {
  for (const workers of [10, 30]) {
    result.stress[`${path} @${workers}`] = await concurrent(path, 200, workers);
  }
}

result.finishedAt = new Date().toISOString();
const text = JSON.stringify(result, null, 2);
if (out) writeFileSync(out, text);
console.log(text);
