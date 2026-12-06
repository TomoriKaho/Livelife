import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';

const code = ts.transpileModule(readFileSync(new URL('../src/state/preferences.ts', import.meta.url), 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const deferred = () => { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; };
function setup(request) {
  const exports = {}; let change;
  vm.runInNewContext(code, { exports, require(name) {
    if (name === 'vue') return { reactive: value => value };
    if (name === '../api/auth') return { readAuthToken: () => 'synthetic', onAuthSessionChange: callback => { change = callback; } };
    if (name === '../api/personalization') return { personalRequest: request };
    throw new Error(`Unexpected dependency ${name}`);
  } });
  return { ...exports, change: () => change() };
}

test('concurrent page and shell preference reads share a successful result', async () => {
  const gate = deferred(); let calls = 0;
  const f = setup(() => { calls++; return gate.promise; });
  const a = f.refreshPreferences(), b = f.refreshPreferences();
  const value = { personalized: false }; gate.resolve(value);
  assert.equal(await a, value); assert.equal(await b, value); assert.equal(calls, 1);
});

test('refresh during save waits for confirmed write; earlier GET cannot restore old consent', async () => {
  const old = deferred(), write = deferred();
  const f = setup((path, method) => method === 'PATCH' ? write.promise : old.promise);
  const stale = f.refreshPreferences(); const saved = f.savePreferences({ personalized: false });
  const fresh = f.refreshPreferences(); const value = { personalized: false };
  write.resolve(value); assert.equal(await saved, value); assert.equal(await fresh, value);
  old.resolve({ personalized: true }); assert.equal(await stale, null);
  assert.equal(f.preferenceState.value, value);
});

test('account change discards old read without interfering with the next account request', async () => {
  const old = deferred(), next = deferred(); let calls = 0;
  const f = setup(() => ++calls === 1 ? old.promise : next.promise);
  const stale = f.refreshPreferences(); f.change(); const fresh = f.refreshPreferences();
  old.resolve({ identity: 'staff' }); assert.equal(await stale, null);
  const value = { identity: 'visitor' }; next.resolve(value);
  assert.equal(await fresh, value); assert.equal(f.preferenceState.value, value);
});
