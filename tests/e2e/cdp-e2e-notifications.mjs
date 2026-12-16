// Drives frontend/scripts/e2e-notifications.browser.mjs through CDP against the real local backend.
import fs from 'node:fs';
import { outFile, CREDENTIALS_FILE, ACTIVITIES_FILE } from './_env.mjs';

const CDP = 'http://127.0.0.1:9222';
const APP = 'http://127.0.0.1:8765';
const API = 'http://127.0.0.1:8000';
const OUT = outFile('e2e-notifications-results.json');
const CREDENTIALS = CREDENTIALS_FILE;
const SEED = ACTIVITIES_FILE;

const payload = { ranAt: new Date().toISOString(), app: APP, api: API, preflight: null, ok: false, error: null, ms: null, results: [] };

function finish(code) {
  fs.writeFileSync(OUT, JSON.stringify(payload, null, 2), 'utf8');
  console.log(JSON.stringify(payload, null, 2));
  process.exit(code);
}

const activity = JSON.parse(fs.readFileSync(SEED, 'utf8'));
let credentials = null;
try {
  credentials = JSON.parse(fs.readFileSync(CREDENTIALS, 'utf8'));
} catch (cause) {
  payload.error = 'missing credentials; run create-onboarding-user.py first';
  finish(3);
}

let preflightOk = false;
try {
  const response = await fetch(API + '/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email: credentials.email, password: credentials.password, remember: false }),
  });
  const body = await response.json().catch(() => null);
  if (response.status === 200 && body && body.access_token) {
    payload.preflight = 'login 200 for ' + credentials.email;
    preflightOk = true;
    await fetch(API + '/auth/logout', { method: 'POST', headers: { Authorization: 'Bearer ' + body.access_token } });
  } else {
    payload.preflight = 'login status ' + response.status;
  }
} catch (cause) {
  payload.preflight = 'error ' + String(cause && cause.message ? cause.message : cause);
}

if (!preflightOk) {
  payload.error = payload.preflight;
  finish(3);
}

const target = (await (await fetch(CDP + '/json/list')).json()).find(t => t.type === 'page');
if (!target) throw new Error('no page target on 9222');

const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((res, rej) => { ws.addEventListener('open', res); ws.addEventListener('error', rej); });

let seq = 0;
const pending = new Map();
ws.addEventListener('message', ev => {
  const m = JSON.parse(ev.data);
  const p = pending.get(m.id);
  if (p) { pending.delete(m.id); p(m); }
});

function send(method, params = {}, timeout = 30000) {
  const id = ++seq;
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => { pending.delete(id); reject(new Error('timeout ' + method)); }, timeout);
    pending.set(id, m => { clearTimeout(timer); m.error ? reject(new Error(m.error.message)) : resolve(m.result); });
    ws.send(JSON.stringify({ id, method, params }));
  });
}

async function evaluate(expression, timeout = 120000) {
  const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true, userGesture: true }, timeout);
  if (r.exceptionDetails) {
    const d = r.exceptionDetails;
    const detail = d.exception ? (d.exception.description || String(d.exception.value)) : d.text;
    return { ok: false, error: String(detail || 'exception') };
  }
  return { ok: true, value: r.result.value };
}

const sleep = ms => new Promise(r => setTimeout(r, ms));

await send('Page.enable');
await send('Runtime.enable');
await send('Emulation.setDeviceMetricsOverride', { width: 375, height: 667, deviceScaleFactor: 2, mobile: true });
await send('Page.navigate', { url: APP + '/#/onboarding' });
await sleep(4000);

const started = Date.now();
const outcome = await evaluate(
  '(async () => { const m = await import("/scripts/e2e-notifications.browser.mjs?t=' + Date.now() + '"); return await m.verifyNotificationsChain(' + JSON.stringify(credentials) + ', ' + JSON.stringify(activity) + '); })()',
  180000
);
payload.ms = Date.now() - started;
payload.ok = outcome.ok;
payload.results = outcome.ok ? outcome.value : [];
payload.error = outcome.ok ? null : outcome.error;

const version = await send('Browser.getVersion', {});
payload.browser = version.product + ' ' + version.revision;
fs.writeFileSync(OUT, JSON.stringify(payload, null, 2), 'utf8');

for (const line of payload.results) console.log('PASS ' + line);
if (!payload.ok) console.log('FAIL ' + payload.error);
console.log('ms ' + payload.ms + '  written: ' + OUT);
ws.close();
