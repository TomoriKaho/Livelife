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
const deferred = () => { let fulfil; const promise = new Promise(done => { fulfil = done; }); return { promise, fulfil }; };
const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
function setup(fetch) {
  const exports = {}, sessionStorage = storage(), listeners = new Map();
  vm.runInNewContext(code, {
    exports, localStorage: storage(), sessionStorage, AbortSignal, URL, Response, fetch,
    window: { addEventListener: (name, handler) => listeners.set(name, handler) },
    require(name) {
      if (name === 'vue') return { reactive: value => value };
      if (name === '../platform/android-config') return { checkAndroidStatus: async () => {}, androidState: { config: null } };
      if (name === '../platform/runtime-config') return { previewState: { enabled: false, config: null } };
      if (name === '../platform/web') return { getApiBaseUrl: () => 'https://synthetic.invalid' };
      if (name === './auth-return') return { safeReturnTo };
      throw new Error(`Unexpected dependency ${name}`);
    },
  });
  return exports;
}

test('a logout response arriving after an account switch cannot clear the newer session', async () => {
  const gate = deferred();
  const f = setup(() => gate.promise);
  f.writeAuthToken('account-a');
  const pending = f.logout();
  await new Promise(setImmediate);
  f.writeAuthToken('account-b');
  gate.fulfil(new Response(null, { status: 204 }));
  await pending;
  assert.equal(f.readAuthToken(), 'account-b');
});

test('logout clears the session that issued it', async () => {
  const f = setup(async () => new Response(null, { status: 204 }));
  f.writeAuthToken('account-a');
  await f.logout();
  assert.equal(f.readAuthToken(), null);
});

test('account deletion clears only the session that requested it', async () => {
  const f = setup(async () => new Response(null, { status: 204 }));
  f.writeAuthToken('account-a');
  await f.deleteAccount('synthetic-password');
  assert.equal(f.readAuthToken(), null);

  const gate = deferred();
  const late = setup(() => gate.promise);
  late.writeAuthToken('account-a');
  const pending = late.deleteAccount('synthetic-password');
  await new Promise(setImmediate);
  late.writeAuthToken('account-b');
  gate.fulfil(new Response(null, { status: 204 }));
  await pending;
  assert.equal(late.readAuthToken(), 'account-b');
});

test('a rejected password change keeps the session while an expired one drops it', async () => {
  const rejected = setup(async () => json({ detail: 'wrong password' }, 400));
  rejected.writeAuthToken('account-a');
  await assert.rejects(rejected.changePassword('synthetic-old', 'synthetic-new'));
  assert.equal(rejected.readAuthToken(), 'account-a');

  const expired = setup(async () => new Response(null, { status: 401 }));
  expired.writeAuthToken('account-a');
  await assert.rejects(expired.changePassword('synthetic-old', 'synthetic-new'));
  assert.equal(expired.readAuthToken(), null);
});

test('a successful reset signs out only the account the email belongs to', async () => {
  const f = setup(async () => new Response(null, { status: 204 }));
  f.writeAuthToken('account-a');
  f.authState.user = { id: 'a', email: 'owner@pku.edu.cn' };
  await f.resetPassword('other@pku.edu.cn', '123456', 'synthetic-new-password');
  assert.equal(f.readAuthToken(), 'account-a');
  await f.resetPassword(' Owner@pku.edu.cn ', '123456', 'synthetic-new-password');
  assert.equal(f.readAuthToken(), null);
});

test('anonymous account requests never attach a stored credential', async () => {
  let headers;
  const f = setup(async (_url, init) => { headers = init.headers; return new Response(null, { status: 204 }); });
  f.writeAuthToken('account-a');
  await f.sendEmailCode('synthetic@pku.edu.cn');
  assert.equal(headers.Authorization, undefined);
});

test('an older verification cannot finish or detach a new verification of the same token', async () => {
  const first = deferred(), second = deferred();
  let calls = 0;
  const f = setup(() => (++calls === 1 ? first : second).promise);
  f.writeAuthToken('session');
  const previous = f.restoreSession();
  await new Promise(setImmediate);
  f.writeAuthToken('session');
  const current = f.restoreSession();
  await new Promise(setImmediate);
  first.fulfil(json({}, 401));
  assert.equal(await previous, null);
  assert.equal(calls, 2);
  assert.equal(f.readAuthToken(), 'session');
  assert.equal(f.authState.phase, 'verifying');
  assert.equal(f.restoreSession(), current);
  second.fulfil(json({ id: 'a', email: 'a@example.invalid' }));
  assert.equal((await current)?.id, 'a');
  assert.equal(f.authState.phase, 'ready');
});

test('clearing the session while verification is pending prevents a late success from signing back in', async () => {
  const gate = deferred();
  const f = setup(() => gate.promise);
  f.writeAuthToken('session-a');
  const previous = f.restoreSession();
  await new Promise(setImmediate);
  f.clearSession();
  gate.fulfil(json({ id: 'a', email: 'a@example.invalid' }));
  assert.equal(await previous, null);
  assert.equal(f.readAuthToken(), null);
  assert.equal(f.authState.user, null);
  assert.equal(f.authState.phase, 'anonymous');
});

test('a password change waiting for verification stays bound to the original session', async () => {
  for (const outcome of ['verified', 'switched', 'cleared', 'expired']) {
    const gate = deferred();
    const calls = [];
    const f = setup((url, { method, headers }) => {
      calls.push([method, new URL(url).pathname, headers.Authorization]);
      return method === 'GET' ? gate.promise : new Response(null, { status: 204 });
    });
    f.writeAuthToken('session-a');
    const restore = f.restoreSession();
    const change = f.changePassword('synthetic-old', 'synthetic-new');
    await new Promise(setImmediate);
    const verification = ['GET', '/auth/me', 'Bearer session-a'];
    assert.deepEqual(calls, [verification]);
    if (outcome === 'switched') f.writeAuthToken('session-b');
    if (outcome === 'cleared') f.clearSession();
    gate.fulfil(outcome === 'expired' ? json({}, 401) : json({ id: 'a', email: 'a@example.invalid' }));
    if (outcome === 'verified') {
      await change;
      assert.deepEqual(calls, [verification, ['POST', '/auth/password', 'Bearer session-a']]);
    } else {
      await assert.rejects(change, /登录状态已变更/);
      assert.deepEqual(calls, [verification], outcome);
      assert.equal(f.readAuthToken(), outcome === 'switched' ? 'session-b' : null);
    }
    await restore;
  }
});

test('deleting an account waits for GET /auth/me and never runs after verification fails', async () => {
  const gate = deferred();
  const methods = [];
  const f = setup((_url, { method }) => {
    methods.push(method);
    return method === 'GET' ? gate.promise : new Response(null, { status: 204 });
  });
  f.writeAuthToken('session-a');
  const restore = f.restoreSession();
  const deletion = f.deleteAccount('synthetic-password');
  await new Promise(setImmediate);
  assert.deepEqual(methods, ['GET']);
  gate.fulfil(json({}, 503));
  await assert.rejects(deletion, /尚未确认/);
  assert.equal(await restore, null);
  assert.deepEqual(methods, ['GET']);
  assert.equal(f.readAuthToken(), 'session-a');
});

test('offline, timeout and service failures block writes until a successful retry', async () => {
  for (const failure of [
    () => { throw new TypeError('offline'); },
    () => { throw new DOMException('timeout', 'TimeoutError'); },
    () => json({}, 503),
  ]) {
    const methods = [];
    const f = setup((_url, { method }) => {
      methods.push(method);
      if (methods.length === 1) return failure();
      if (method === 'GET') return json({ id: 'a', email: 'a@example.invalid' });
      return new Response(null, { status: 204 });
    });
    f.writeAuthToken('session-a');
    assert.equal(await f.restoreSession(), null);
    assert.equal(f.authState.phase, 'retryable');
    await assert.rejects(f.changePassword('synthetic-old', 'synthetic-new'), /尚未确认/);
    await assert.rejects(f.deleteAccount('synthetic-password'), /尚未确认/);
    assert.deepEqual(methods, ['GET']);
    assert.equal(f.readAuthToken(), 'session-a');
    assert.equal((await f.restoreSession())?.id, 'a');
    assert.equal(f.authState.phase, 'ready');
    await f.changePassword('synthetic-old', 'synthetic-new');
    assert.deepEqual(methods, ['GET', 'GET', 'POST']);
  }
});

test('an unusable verification response cannot enable protected writes', async () => {
  for (const response of [
    new Response(null, { status: 204 }), new Response('invalid json'),
    json({ id: 'a' }), json({ id: '', email: 'a@example.invalid' }),
  ]) {
    let calls = 0;
    const f = setup(() => { calls++; return response; });
    f.writeAuthToken('session-a');
    const result = await f.restoreSession();
    assert.equal(f.authState.phase, 'retryable');
    assert.equal(result, null);
    assert.equal(f.readAuthToken(), 'session-a');
    await assert.rejects(f.changePassword('synthetic-old', 'synthetic-new'), /尚未确认/);
    assert.equal(calls, 1);
  }
});
