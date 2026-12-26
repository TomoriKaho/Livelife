import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';

const code = ts.transpileModule(readFileSync(new URL('../src/api/profile.ts', import.meta.url), 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const deferred = () => { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; };
function setup(fetch, status = async () => {}) {
  const exports = {}, authState = { revision: 0 }; let token = 'a', clears = 0;
  vm.runInNewContext(code, { exports, AbortController, setTimeout, clearTimeout, fetch,
    require(name) {
      if (name === './auth') return { authState, readAuthToken: () => token, holdUntilConfirmed: async () => {}, writeAuthToken() {}, clearSession() { clears++; token = null; authState.revision++; } };
      if (name === '../platform/web') return { getApiBaseUrl: () => 'https://synthetic.invalid' };
      if (name === '../platform/android-config') return { checkAndroidStatus: status };
      if (name === '../platform/runtime-config') return { previewState: { enabled: false } };
      throw new Error(`Unexpected dependency ${name}`);
    },
  });
  return { ...exports, get clears() { return clears; }, change() { token = 'b'; authState.revision++; } };
}
test('session change during platform gate does not send the old request', async () => {
  const gate = deferred(); let calls = 0;
  const f = setup(async () => { calls++; }, () => gate.promise);
  const pending = f.fetchProfile(); f.change(); gate.resolve();
  assert.equal((await pending).ok, false); assert.equal(calls, 0);
});
test('late 401 cannot clear the next account session', async () => {
  const gate = deferred(); const f = setup(() => gate.promise);
  const pending = f.fetchProfile(); await new Promise(setImmediate); f.change();
  gate.resolve(new Response(null, { status: 401 }));
  assert.equal((await pending).ok, false); assert.equal(f.clears, 0);
});
test('session change while reading a successful body rejects the acknowledgement', async () => {
  const gate = deferred(); const f = setup(async () => ({ ok: true, status: 200, headers: new Headers(), json: () => gate.promise }));
  const pending = f.updateProfile({ avatar_id: 'leaf' }); await new Promise(setImmediate); f.change();
  gate.resolve({ display_name: '旧账号', bio: '', interests: [], avatar_id: 'leaf' });
  assert.equal((await pending).ok, false);
});
test('malformed successful receipt fails; current 401 clears the expired session', async () => {
  const f = setup(async () => Response.json({ avatar_id: 'leaf' }));
  assert.equal((await f.updateProfile({ avatar_id: 'leaf' })).ok, false);
  const expired = setup(async () => new Response(null, { status: 401 }));
  assert.equal((await expired.fetchProfile()).ok, false); assert.equal(expired.clears, 1);
});
