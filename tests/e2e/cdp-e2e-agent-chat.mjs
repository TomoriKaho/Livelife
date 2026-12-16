// Drives frontend/scripts/e2e-agent-chat.browser.mjs through CDP against the real local backend.
import fs from 'node:fs';
import { outFile, CREDENTIALS_FILE, ACTIVITIES_FILE } from './_env.mjs';

const CDP = 'http://127.0.0.1:9222';
const APP = 'http://127.0.0.1:8765';
const API = 'http://127.0.0.1:8000';
const STUB = 'http://127.0.0.1:8899';
const OUT = outFile('e2e-agent-chat-results.json');
const CREDENTIALS = CREDENTIALS_FILE;

const payload = { ranAt: new Date().toISOString(), app: APP, api: API, preflight: null, ok: false, error: null, ms: null, results: [], llmStub: null };

function finish(code) {
  fs.writeFileSync(OUT, JSON.stringify(payload, null, 2), 'utf8');
  console.log(JSON.stringify(payload, null, 2));
  process.exit(code);
}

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

// Make sure the local model endpoint is the lightweight stub and clear its request log.
try {
  const health = await (await fetch(STUB + '/health')).json();
  if (!health || !health.ok) throw new Error('stub health not ok');
  await fetch(STUB + '/reset');
} catch (cause) {
  payload.error = 'llm stub not reachable at ' + STUB + ': ' + (cause && cause.message ? cause.message : cause);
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

async function evaluate(expression, timeout = 180000) {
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
  '(async () => { const m = await import("/scripts/e2e-agent-chat.browser.mjs?t=' + Date.now() + '"); return await m.verifyAgentChatChain(' + JSON.stringify(credentials) + '); })()',
  180000
);
payload.ms = Date.now() - started;
payload.ok = outcome.ok;
payload.results = outcome.ok ? outcome.value : [];
payload.error = outcome.ok ? null : outcome.error;

// Driver-side check: the real backend must have called the configured model endpoint with records.
try {
  const stub = await (await fetch(STUB + '/requests')).json();
  const calls = stub.requests || [];
  payload.llmStub = {
    count: stub.count,
    last: calls.length ? {
      path: calls[calls.length - 1].path,
      model: calls[calls.length - 1].model,
      stream: calls[calls.length - 1].stream,
      message_count: calls[calls.length - 1].message_count,
      has_public_records: calls[calls.length - 1].has_public_records,
      has_seed_record: calls[calls.length - 1].has_seed_record,
      last_user_prefix: calls[calls.length - 1].last_user_prefix.slice(0, 40),
    } : null,
  };
  if (payload.ok) {
    const last = calls[calls.length - 1];
    if (!last || last.model !== 'local-e2e-model' || !last.has_public_records || !last.has_seed_record) {
      payload.ok = false;
      payload.error = 'the model endpoint was not called with the retrieved seed record';
    } else {
      payload.results.push('09 local OpenAI-compatible stub received ' + calls.length + ' request (model local-e2e-model, records incl. E2E-ACTIVITY) from the real backend');
    }
  }
} catch (cause) {
  payload.llmStub = { error: String(cause && cause.message ? cause.message : cause) };
  if (payload.ok) { payload.ok = false; payload.error = 'could not read llm stub request log'; }
}

const version = await send('Browser.getVersion', {});
payload.browser = version.product + ' ' + version.revision;
fs.writeFileSync(OUT, JSON.stringify(payload, null, 2), 'utf8');

for (const line of payload.results) console.log('PASS ' + line);
if (!payload.ok) console.log('FAIL ' + payload.error);
console.log('ms ' + payload.ms + '  written: ' + OUT);
ws.close();
process.exit(payload.ok ? 0 : 1);
