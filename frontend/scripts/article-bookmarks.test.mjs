import test from 'node:test';
import assert from 'node:assert/strict';
import { createArticleBookmarks } from '../src/state/article-bookmarks-core.ts';
import { validProcessing } from '../src/api/content-processing.ts';

const deferred = () => { let resolve, reject; const promise = new Promise((a,b) => { resolve = a; reject = b; }); return { promise, resolve, reject }; };
const item = { id: 'article-a', saved_at: '2026-12-06T00:00:00Z', available: true, title: '合成原文', platform: 'test', source_name: null, source_url: null, published_at: null, excerpt: '原文', processing: null };
function fixture(overrides = {}) {
  let token = 'a';
  const driver = { membership: async () => [], page: async () => ({ items: [item], total: 1, next_offset: null }), save: async () => item, remove: async () => {}, ...overrides };
  const api = createArticleBookmarks(driver, () => token);
  return { api, driver, change(value) { token = value; api.clear(); } };
}

test('confirmed save/remove is idempotent under double clicks and never claims optimistic success', async () => {
  const gate = deferred(); let writes = 0;
  const { api } = fixture({ save: async () => { writes++; return gate.promise; } });
  await api.membership([item.id]);
  const save = api.toggle(item.id); await api.toggle(item.id);
  assert.equal(api.state.saved[item.id], false); assert.equal(writes, 1); assert.equal(api.state.busy[item.id], true);
  gate.resolve(item); await save; assert.equal(api.state.saved[item.id], true);
  await api.toggle(item.id); assert.equal(api.state.saved[item.id], false);
});

test('uncertain failed save retains status and supports explicit idempotent retry', async () => {
  let calls = 0;
  const { api } = fixture({ save: async () => { if (++calls === 1) throw new Error('uncertain'); return item; } });
  await api.membership([item.id]); await api.toggle(item.id);
  assert.equal(api.state.saved[item.id], false); assert.equal(api.state.errors[item.id], 'uncertain');
  await api.toggle(item.id); assert.equal(api.state.saved[item.id], true);
});

test('switching account discards delayed private list, membership and write results', async () => {
  for (const operation of ['list', 'membership', 'save']) {
    const gate = deferred();
    const f = fixture({ page: () => gate.promise, membership: () => gate.promise, save: () => gate.promise });
    let pending;
    if (operation === 'list') pending = f.api.load();
    if (operation === 'membership') pending = f.api.membership([item.id]);
    if (operation === 'save') { f.api.state.saved[item.id] = false; pending = f.api.toggle(item.id); }
    f.change('b'); gate.resolve(operation === 'list' ? { items: [item], total: 1, next_offset: null } : operation === 'membership' ? [item.id] : item);
    await pending;
    assert.deepEqual(f.api.state.items, []); assert.deepEqual(f.api.state.saved, {}); assert.deepEqual(f.api.state.busy, {});
  }
});

test('late membership cannot overwrite a confirmed save', async () => {
  const gate = deferred();
  const { api } = fixture({ membership: () => gate.promise });
  api.state.saved[item.id] = false;
  const read = api.membership([item.id]); await api.toggle(item.id);
  gate.resolve([]); await read; assert.equal(api.state.saved[item.id], true);
});

test('parallel membership requests for different cards both complete without leaving unknown states', async () => {
  const a = deferred(), b = deferred();
  const { api } = fixture({ membership: ids => ids[0] === 'a' ? a.promise : b.promise });
  const first = api.membership(['a']), second = api.membership(['b']);
  b.resolve([]); a.resolve(['a']); await Promise.all([first, second]);
  assert.equal(api.state.saved.a, true); assert.equal(api.state.saved.b, false);
});

test('list started during a removal cannot resurrect it after confirmation', async () => {
  const gate = deferred(), list = deferred();
  const { api } = fixture({ remove: () => gate.promise, page: () => list.promise });
  api.state.saved[item.id] = true;
  const removal = api.toggle(item.id), loading = api.load();
  gate.resolve(); await removal;
  list.resolve({ items: [item], total: 1, next_offset: null }); await loading;
  assert.equal(api.state.saved[item.id], false); assert.deepEqual(api.state.items, []); assert.equal(api.state.loading, false);
});

test('unavailable entries remain removable and failed pagination preserves prior page', async () => {
  let calls = 0;
  const unavailable = { ...item, available: false, excerpt: '', source_url: null };
  const { api } = fixture({ page: async () => { if (++calls > 1) throw new Error('offline'); return { items: [unavailable], total: 2, next_offset: 1 }; } });
  await api.load(); await api.load(true);
  assert.equal(api.state.items.length, 1); assert.equal(api.state.next, 1); assert.equal(api.state.error, 'offline');
  await api.toggle(item.id); assert.equal(api.state.items.length, 0);
  assert.equal(api.state.next, 0); // Local removal must not skip the next server row.
});

test('public processing metadata permits explicit failures but rejects unknown IDs and malformed evidence', () => {
  const value = { state: 'ready', content_hash: 'a'.repeat(64), version: 'campus-interests-v1', job_id: null, processed_at: null, summary_quote: '原文', tags: [{ tag: 'lecture', label: '学术讲座', quote: '原文' }], error: null };
  assert(validProcessing(value)); assert(validProcessing({ ...value, state: 'failed', tags: [], summary_quote: null, error: 'model_not_configured' }));
  assert(!validProcessing({ ...value, tags: [{ tag: 'custom', label: '自定义', quote: '文本' }] }));
  assert(!validProcessing({ ...value, tags: [...value.tags, ...value.tags] }));
  assert(!validProcessing({ ...value, state: 'invented' }));
});
