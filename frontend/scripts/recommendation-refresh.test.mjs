import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';
import { effectScope, nextTick, reactive, ref, watch } from 'vue';

const source = readFileSync(new URL('../src/components/RecommendationList.vue', import.meta.url), 'utf8');
const script = source.match(/<script setup lang="ts">([\s\S]*?)<\/script>/)[1];
const code = ts.transpileModule(`${script}\nexports.state = { items, loading, error };`, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const deferred = () => { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; };
const page = title => ({ items: [{ id: title, title }], next_offset: null, mode: 'general', notice: '' });
const settled = async () => { await nextTick(); await new Promise(setImmediate); };

test('refresh replaces recommendations and discards results from before refresh or account change', async () => {
  const scope = effectScope(), props = reactive({ activityOnly: false, compact: false, refreshRevision: 0 });
  const authState = reactive({ revision: 0 }), calls = [], exports = {};
  let dispose;
  try {
    scope.run(() => vm.runInNewContext(code, {
      exports, URLSearchParams, Date,
      defineProps: () => props, withDefaults: value => value,
      require(name) {
        if (name === 'vue') return { ref, watch, onBeforeUnmount: callback => { dispose = callback; } };
        if (name === '../api/auth') return { authState };
        if (name === '../api/personalization') return { personalRequest: () => { const gate = deferred(); calls.push(gate); return gate.promise; } };
        if (name === '../state/preferences') return { preferenceState: reactive({ loaded: false, revision: 0 }) };
        if (name === '../platform/location-tracker') return { currentLocation: ref(null), locationEnabled: ref(false) };
        throw new Error(`Unexpected dependency ${name}`);
      },
    }));
    assert.equal(calls.length, 1);
    props.refreshRevision++;
    await nextTick();
    assert.equal(calls.length, 2);
    calls[1].resolve(page('刷新后的原文')); await settled();
    calls[0].resolve(page('已过期原文')); await settled();
    assert.equal(exports.state.items.value[0].title, '刷新后的原文');
    props.refreshRevision++; await nextTick();
    authState.revision++; await nextTick();
    assert.equal(exports.state.items.value.length, 0);
    calls[2].resolve(page('旧账号的推荐')); await settled();
    assert.equal(exports.state.items.value.length, 0);
    calls[3].resolve(page('新账号的推荐')); await settled();
    assert.equal(exports.state.items.value[0].title, '新账号的推荐');
    assert.equal(exports.state.loading.value, false);
  } finally { dispose?.(); scope.stop(); }
});
