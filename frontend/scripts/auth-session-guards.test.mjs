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
