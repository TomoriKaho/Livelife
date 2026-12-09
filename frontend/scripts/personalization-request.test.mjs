import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';

const code = ts.transpileModule(readFileSync(new URL('../src/api/personalization.ts', import.meta.url), 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const deferred = () => { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; };
function setup(fetch, check = async () => {}) {
  const state = { token: 'synthetic-a', revision: 1, cleared: 0 };
  const authState = { get revision() { return state.revision; } };
  const exports = {};
  vm.runInNewContext(code, { exports, AbortController, setTimeout, clearTimeout, fetch,
    require(name) {
      if (name === './auth') return { authState, readAuthToken: () => state.token, holdUntilConfirmed: async () => {}, clearSession: () => { state.cleared++; state.token = null; state.revision++; } };
      if (name === '../platform/android-config') return { checkAndroidStatus: check };
      if (name === '../platform/web') return { getApiBaseUrl: () => 'http://isolated.invalid' };
      if (name === '../platform/runtime-config') return { previewState: { enabled: false } };
      throw new Error(`Unexpected dependency ${name}`);
    },
  });
  return { request: exports.personalRequest, state };
}

test('account change during native configuration prevents sending a stale write', async () => {
  const gate = deferred(); let calls = 0;
  const { request, state } = setup(async () => { calls++; }, () => gate.promise);
  const pending = request('/preferences/me', 'PATCH', { reminders: true });
  state.token = 'synthetic-b'; state.revision++; gate.resolve();
  await assert.rejects(pending, /账号已变更/); assert.equal(calls, 0);
});

test('same token reused by a new session cannot accept a delayed decoded private response', async () => {
  const body = deferred(), decoding = deferred();
  const { request, state } = setup(async () => ({ status: 200, ok: true, headers: new Headers(), json: () => { decoding.resolve(); return body.promise; } }));
  const pending = request('/notifications'); await decoding.promise;
  state.revision++; body.resolve({ items: [{ title: 'old private notice' }] });
  await assert.rejects(pending, /账号已变更/);
});

test('late unauthorized response cannot log out a newer session with the same token', async () => {
  const reply = deferred(); const { request, state } = setup(() => reply.promise);
  const pending = request('/preferences/me'); await Promise.resolve();
  state.revision++; reply.resolve({ status: 401, ok: false, headers: new Headers() });
  await assert.rejects(pending, /账号已变更/); assert.equal(state.cleared, 0);
});
