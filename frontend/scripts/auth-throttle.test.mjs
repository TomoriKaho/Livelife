import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';
import { safeReturnTo } from '../src/api/auth-return.ts';

const code = ts.transpileModule(readFileSync(new URL('../src/api/auth.ts', import.meta.url), 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const storage = () => { const map = new Map(); return { getItem: key => map.get(key) ?? null, setItem: (key, value) => map.set(key, value), removeItem: key => map.delete(key) }; };
function setup({ localStorage = storage(), config, fetch } = {}) {
  const exports = {}, sessionStorage = storage(), listeners = new Map();
  const previewState = { enabled: config !== undefined, config };
  vm.runInNewContext(code, { exports, localStorage, sessionStorage, AbortSignal, URL,
    window: { addEventListener: (name, handler) => listeners.set(name, handler) }, fetch,
    require(name) {
      if (name === 'vue') return { reactive: value => value };
      if (name === '../platform/android-config') return { checkAndroidStatus: async () => {}, androidState: { config: null } };
      if (name === '../platform/runtime-config') return { previewState };
      if (name === '../platform/web') return { getApiBaseUrl: () => 'https://synthetic.invalid' };
      if (name === './auth-return') return { safeReturnTo };
      throw new Error(`Unexpected dependency ${name}`);
    },
  });
  return { ...exports, sessionStorage, previewState, storageChanged: key => listeners.get('storage')({ key, storageArea: localStorage }) };
}
test('429 carries bounded retry seconds and preserves an existing session for login and password change', async () => {
  for (const [header, expected] of [['30', 30], ['0', 1], ['999999', 900], ['NaN', 60], [null, 60]]) {
    const f = setup({ fetch: async () => new Response(null, { status: 429,
      headers: header === null ? {} : { 'Retry-After': header } }) });
    f.writeAuthToken('synthetic-existing-session');
    for (const work of [() => f.login('synthetic@pku.edu.cn', 'synthetic', false), () => f.changePassword('synthetic', 'synthetic-new')]) {
      await assert.rejects(work, error => error instanceof f.AuthRateLimitError && error.retryAfter === expected && error.message.includes(`${expected} 秒`));
      assert.equal(f.sessionStorage.getItem('livelife.auth.token'), 'synthetic-existing-session');
    }
  }
});

const origin = 'https://preview.invalid', sha = 'a'.repeat(40), branch = 'b'.repeat(32);
const staging = { backend_mode: 'staging', backend_sha: sha, api_base_url: origin + '/api/staging/' };
const own = { backend_mode: 'own', backend_sha: sha, api_base_url: origin + '/api/versions/be-' + sha + '-' + branch + '/' };

test('paired backends keep independent remembered and tab-only sessions on the same origin', () => {
  const localStorage = storage();
  localStorage.setItem('livelife.auth.token', 'legacy');
  const calendar = setup({ localStorage, config: staging });
  const agent = setup({ localStorage, config: own });
  assert.equal(agent.readAuthToken(), null);
  calendar.writeAuthToken('staging-session', true);
  agent.writeAuthToken('branch-session', true);
  assert.equal(calendar.readAuthToken(), 'staging-session');
  assert.equal(agent.readAuthToken(), 'branch-session');
  calendar.clearSession();
  assert.equal(agent.readAuthToken(), 'branch-session');
  assert.equal(localStorage.getItem('livelife.auth.token'), 'legacy');

  const otherTab = setup({ localStorage, config: own });
  assert.equal(otherTab.readAuthToken(), 'branch-session');
  agent.writeAuthToken('tab-session', false);
  assert.equal(otherTab.readAuthToken(), null);
  assert.equal(agent.readAuthToken(), 'tab-session');
  calendar.writeAuthToken('other-session', true);
  assert.equal(agent.readAuthToken(), 'tab-session');
});

test('storage notifications follow the backend database across releases and ignore other previews', () => {
  const localStorage = storage(), agent = setup({ localStorage, config: own });
  let key, changes = 0;
  const set = localStorage.setItem;
  localStorage.setItem = (name, value) => { key = name; set(name, value); };
  agent.writeAuthToken('remembered', true);
  const agentKey = key;
  agent.onAuthSessionChange(() => { changes++; });
  setup({ localStorage, config: staging }).writeAuthToken('staging', true);
  agent.storageChanged(key);
  assert.equal(changes, 0);
  agent.storageChanged(agentKey);
  assert.equal(changes, 1);
  const nextSha = 'c'.repeat(40);
  agent.previewState.config = { ...own, backend_mode: 'fixed', backend_sha: nextSha, api_base_url: own.api_base_url.replace(sha, nextSha) };
  assert.equal(agent.readAuthToken(), 'remembered');
  agent.previewState.config = { ...own, api_base_url: own.api_base_url.replace(branch, 'd'.repeat(32)) };
  assert.equal(agent.readAuthToken(), null);
  agent.previewState.config = { ...own, api_base_url: origin + '/api/versions/be-' + sha + '/' };
  assert.equal(agent.readAuthToken(), null);
  agent.previewState.config = null;
  assert.equal(agent.readAuthToken(), null);
  assert.throws(() => agent.writeAuthToken('unknown', true));
});

test('session restoration preserves credentials on a transient failure and drops a confirmed 401', async () => {
  let status = 503;
  const tab = setup({ config: own, fetch: async () => new Response('{}', {
    status, headers: { 'X-Livelife-Backend-SHA': sha },
  }) });
  tab.writeAuthToken('test-session', true);
  assert.equal(tab.authState.phase, 'anonymous');
  assert.equal(await tab.restoreSession(), null);
  assert.equal(tab.readAuthToken(), 'test-session');
  assert.equal(tab.authState.phase, 'retryable');
  status = 401;
  assert.equal(await tab.restoreSession(), null);
  assert.equal(tab.readAuthToken(), null);
  assert.equal(tab.authState.phase, 'anonymous');
});

test('a 401 from a mismatched preview backend cannot invalidate a session', async () => {
  const tab = setup({ config: own, fetch: () => new Response(null, {
    status: 401, headers: { 'X-Livelife-Backend-SHA': 'c'.repeat(40) },
  }) });
  tab.writeAuthToken('test-session', true);
  assert.equal(await tab.restoreSession(), null);
  assert.equal(tab.readAuthToken(), 'test-session');
  assert.equal(tab.authState.phase, 'retryable');
});

test('one in-flight restoration is shared and a retryable session does not send a password change', async () => {
  let calls = 0;
  let release;
  const shared = setup({ config: own, fetch: () => {
    calls += 1;
    return new Promise(resolve => {
      release = () => resolve(new Response(JSON.stringify({ id: 'user', email: 'a@pku.edu.cn' }), {
        status: 200, headers: { 'X-Livelife-Backend-SHA': sha },
      }));
    });
  } });
  shared.writeAuthToken('shared-session', true);
  const first = shared.restoreSession();
  const second = shared.restoreSession();
  for (let i = 0; i < 10 && calls === 0; i += 1) await new Promise(resolve => setImmediate(resolve));
  assert.equal(calls, 1);
  assert.equal(shared.authState.phase, 'verifying');
  assert.equal(first, second);
  release();
  const users = await Promise.all([first, second]);
  assert.equal(users[0].id, 'user');
  assert.equal(users[1].id, 'user');
  assert.equal(shared.authState.phase, 'ready');

  let attempts = 0;
  const blocked = setup({ config: own, fetch: async () => {
    attempts += 1;
    return new Response('{}', { status: 503, headers: { 'X-Livelife-Backend-SHA': sha } });
  } });
  blocked.writeAuthToken('kept-session', true);
  assert.equal(await blocked.restoreSession(), null);
  assert.equal(blocked.authState.phase, 'retryable');
  await assert.rejects(() => blocked.changePassword('current-password', 'next-password-1'), /尚未确认/);
  assert.equal(attempts, 1);
  assert.equal(blocked.readAuthToken(), 'kept-session');
});

test('the first restore after a storage change verifies the new account independently of late responses', async () => {
  for (const status of [200, 401, 503]) {
    const localStorage = storage();
    const writer = setup({ localStorage });
    const calls = [];
    let releaseA;
    const tab = setup({ localStorage, fetch: (_url, { headers }) => {
      calls.push(headers.Authorization);
      if (calls.length === 1) return new Promise(resolve => { releaseA = resolve; });
      return Response.json({ id: 'b', email: 'b@example.invalid' });
    } });
    writer.writeAuthToken('session-a', true);
    const old = tab.restoreSession();
    await new Promise(setImmediate);
    writer.writeAuthToken('session-b', true);
    tab.storageChanged('livelife.auth.token');
    const current = tab.restoreSession();
    await new Promise(setImmediate);
    assert.deepEqual(calls, ['Bearer session-a', 'Bearer session-b']);
    assert.equal((await current)?.id, 'b');

    releaseA(Response.json({ id: 'a', email: 'a@example.invalid' }, { status }));
    assert.equal(await old, null);
    assert.equal(tab.readAuthToken(), 'session-b');
    assert.equal(tab.authState.user?.id, 'b');
    assert.equal(tab.authState.phase, 'ready');
  }
});

test('storage changes verify the new session before background listeners can write on public pages', async () => {
  for (const status of [200, 503]) {
    const localStorage = storage();
    const calls = [];
    let finishVerification, operation;
    const tab = setup({ localStorage, fetch: (_url, { method, headers }) => {
      calls.push([method, headers.Authorization]);
      if (method === 'GET') return new Promise(resolve => { finishVerification = resolve; });
      return new Response(null, { status: 204 });
    } });
    tab.onAuthSessionChange(() => {
      operation = tab.changePassword('synthetic-old', 'synthetic-new');
    });
    setup({ localStorage }).writeAuthToken('session-b', true);
    tab.storageChanged('livelife.auth.token');
    await new Promise(setImmediate);
    const verification = ['GET', 'Bearer session-b'];
    assert.deepEqual(calls, [verification]);
    finishVerification(Response.json({ id: 'b', email: 'b@example.invalid' }, { status }));
    if (status === 200) {
      await operation;
      assert.deepEqual(calls, [verification, ['POST', 'Bearer session-b']]);
    } else {
      await assert.rejects(operation, /尚未确认/);
      assert.deepEqual(calls, [verification]);
      assert.equal(tab.authState.phase, 'retryable');
    }
  }
});
