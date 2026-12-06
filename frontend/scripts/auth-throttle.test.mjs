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
function setup(wait) {
  const exports = {}, localStorage = storage(), sessionStorage = storage();
  sessionStorage.setItem('livelife.auth.token', 'synthetic-existing-session');
  vm.runInNewContext(code, { exports, localStorage, sessionStorage, AbortSignal,
    window: { addEventListener() {} }, fetch: async () => new Response(null, { status: 429, headers: wait === null ? {} : { 'Retry-After': wait } }),
    require(name) {
      if (name === 'vue') return { reactive: value => value };
      if (name === '../platform/android-config') return { checkAndroidStatus: async () => {} };
      if (name === '../platform/runtime-config') return { previewState: { enabled: false } };
      if (name === '../platform/web') return { getApiBaseUrl: () => 'https://synthetic.invalid' };
      if (name === './auth-return') return { safeReturnTo };
      throw new Error(`Unexpected dependency ${name}`);
    },
  });
  return { ...exports, sessionStorage };
}
test('429 carries bounded retry seconds and preserves an existing session for login and password change', async () => {
  for (const [header, expected] of [['30', 30], ['0', 1], ['999999', 900], ['NaN', 60], [null, 60]]) {
    const f = setup(header);
    for (const work of [() => f.login('synthetic@pku.edu.cn', 'synthetic', false), () => f.changePassword('synthetic', 'synthetic-new')]) {
      await assert.rejects(work, error => error instanceof f.AuthRateLimitError && error.retryAfter === expected && error.message.includes(`${expected} 秒`));
      assert.equal(f.sessionStorage.getItem('livelife.auth.token'), 'synthetic-existing-session');
    }
  }
});
