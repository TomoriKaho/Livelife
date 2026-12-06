import test from 'node:test';
import assert from 'node:assert/strict';
import { createFeedbackHistory } from '../src/pages/more/feedback-history-core.ts';
const detail = { id: 'synthetic', content: '<script>untrusted</script>', submitted_at: '2026-12-06T00:00:00Z', status: 'pending', public_note: null, updated_at: null };
const deferred = () => { let resolve, reject; const promise = new Promise((a,b) => { resolve=a; reject=b; }); return { promise, resolve, reject }; };
function fixture(overrides = {}) {
  let identity = 'a';
  const api = createFeedbackHistory({ page: async () => ({ items: [detail], next_offset: null }), detail: async () => detail, ...overrides }, () => identity);
  return { api, change() { identity='b'; api.clear(); } };
}
test('pagination deduplicates boundaries and preserves prior data/offset after failure', async () => {
  let calls=0;
  const { api } = fixture({ page: async offset => { calls++; if(calls===2) throw new Error('offline'); return { items: [detail], next_offset: offset ? null : 1 }; } });
  await api.load(); await api.load(true);
  assert.equal(api.state.items.length, 1); assert.equal(api.state.next, 1); assert.equal(api.state.error, 'offline');
  await api.load(true); assert.equal(api.state.items.length, 1); assert.equal(api.state.next, null);
});
test('account switch clears data and rejects late list, detail and error responses', async () => {
  for (const kind of ['list', 'detail', 'failure']) {
    const gate=deferred(), f=fixture({ page: () => gate.promise, detail: () => gate.promise });
    const pending=kind==='detail' ? f.api.select(detail.id) : f.api.load();
    f.change();
    if(kind==='failure') gate.reject(new Error('old account error'));
    else gate.resolve(kind==='detail' ? detail : { items:[detail], next_offset:null });
    await pending;
    assert.deepEqual(f.api.state.items, []); assert.equal(f.api.state.detail, null);
    assert.equal(f.api.state.error, ''); assert.equal(f.api.state.detailError, '');
    assert.equal(f.api.state.loading, false); assert.equal(f.api.state.detailLoading, false);
  }
});
test('selection changes hide prior detail immediately and ignore late responses', async () => {
  const old=deferred(), newer=deferred(); const { api }=fixture({ detail:id => id==='a' ? old.promise : newer.promise });
  const a=api.select('a'), b=api.select('b');
  newer.resolve({ ...detail, id:'b', status:'resolved', public_note:'已处理' }); await b;
  old.resolve({ ...detail, id:'a' }); await a;
  assert.equal(api.state.detail.id, 'b');
  await api.select(''); assert.equal(api.state.detail, null); assert.equal(api.state.detailLoading, false);
});
test('a failed detail remains recoverable without exposing the old detail', async () => {
  let calls=0; const { api }=fixture({ detail:async () => { if(++calls===2) throw new Error('not found'); return detail; } });
  await api.select(detail.id); await api.select('missing');
  assert.equal(api.state.detail, null); assert.equal(api.state.detailError, 'not found');
  await api.select(detail.id); assert.equal(api.state.detailError, ''); assert.equal(api.state.detail.id, detail.id);
});
