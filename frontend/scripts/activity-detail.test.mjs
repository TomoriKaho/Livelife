import test from 'node:test';
import assert from 'node:assert/strict';
import { ActivityReadError, activityDetailRoute, activityLocationLabel, activityMapSummary, safeSource, validDetail } from '../src/api/activity-contract.ts';
import { createDetailLoader } from '../src/pages/detail/load.ts';
import { createBrowseContext } from '../src/pages/map/browse-context.ts';
import { timeLabel } from '../src/pages/calendar/time.ts';

const first = '00000000-0000-4000-8000-000000000001', second = '00000000-0000-4000-8000-000000000002';
const deferred = () => { let resolve, reject; const promise = new Promise((a, b) => { resolve = a; reject = b; }); return { promise, resolve, reject }; };
function detail(id = first) {
  return { information: { id, title: null, content: '<script>alert(1)</script> 原文', platform: 'wechat', source_name: null, source_url: null,
    published_at: null, fetched_at: '2026-12-05T00:00:00Z', processed_at: '2026-12-05T00:00:01Z',
    activity_date: null, activity_end_date: null, activity_start_at: null, activity_end_at: null,
    activity_all_day: false, activity_location: null, activity_status: 'scheduled', activity_revision: 0, place: null },
    attendance: 'unknown', registration_text: null, sources: [], changes: [] };
}
test('public detail permits unknown facts but rejects malformed metadata and history before rendering', () => {
  assert.equal(validDetail(detail()), true);
  for (const bad of [null, [], { ...detail(), information: null }, { ...detail(), changes: [null] }, { ...detail(), sources: [null] }]) assert.equal(validDetail(bad), false);
  for (const patch of [{ fetched_at: 'bad' }, { processed_at: null }, { published_at: '2026-12-05T12:00:00' }, { activity_date: '2026-02-30' }, { id: '-'.repeat(36) }, { activity_status: 'invented' }]) {
    assert.equal(validDetail({ ...detail(), information: { ...detail().information, ...patch } }), false);
  }
});
test('only complete absolute HTTP(S) source links are interactive', () => {
  for (const value of ['https://example.org/article?q=1', 'http://example.org/公告']) assert.equal(safeSource(value), true);
  for (const value of ['javascript:alert(1)', 'data:text/html,test', '//example.org', 'https://', 'https:example.org', 'https://ex\nample.org', null]) assert.equal(safeSource(value), false);
  assert.deepEqual(activityDetailRoute({ id: first }), { path: '/detail', query: { id: first } });
});
test('map summary preserves the same public identity, state and room without a favorite account lookup', () => {
  const value = detail();
  Object.assign(value.information, { activity_status: 'cancelled', place: { name: '图书馆', building_id: 'r3249649' },
    location_resolution: { floor: '二层', room: '东区D201' }, source_url: 'javascript:alert(1)' });
  const summary = activityMapSummary(value);
  assert.equal(summary.id, first); assert.equal(summary.activity_status, 'cancelled');
  assert.equal(summary.location_resolution.room, '东区D201'); assert.equal(summary.source_url, null);
  assert.equal(summary.start_at, null); assert.equal(summary.location, '图书馆');
});
test('date-only and all-day activities retain the same time precision in the map summary and detail', () => {
  const value = detail();
  Object.assign(value.information, { activity_date: '2026-12-05', activity_end_date: '2026-12-07' });
  const summary = activityMapSummary(value);
  assert.equal(timeLabel(summary), timeLabel(value.information));
  assert.match(timeLabel(summary), /2026-12-05.*2026-12-07/);
  assert.equal(summary.start_at, null);
  value.information.activity_all_day = true;
  assert.match(timeLabel(activityMapSummary(value)), /全天/);
});
test('a registered place remains known when free-text location is missing, without inventing room precision', () => {
  const value = detail();
  assert.equal(activityLocationLabel(value), '地点待确认');
  value.information.place = { name: '北京大学图书馆', building_id: 'r3249649' };
  assert.equal(activityLocationLabel(value), '北京大学图书馆');
  assert.equal(activityMapSummary(value).location, activityLocationLabel(value));
  value.information.activity_location = '图书馆东区D201';
  assert.equal(activityLocationLabel(value), '图书馆东区D201');
  value.information.activity_location = null; value.information.place = null; value.attendance = 'online';
  assert.match(activityLocationLabel(value), /线上活动/);
});
test('a late success or failure cannot replace the next activity, and route changes cancel prior requests', async () => {
  const a = deferred(), b = deferred(); const signals = []; let state;
  const loader = createDetailLoader((id, signal) => { signals.push(signal); return id === first ? a.promise : b.promise; }, next => { state = next; });
  const old = loader.reload(first), current = loader.reload(second);
  assert.equal(signals[0].aborted, true);
  b.resolve(detail(second)); await current;
  a.reject(new Error('old network failure')); await old;
  assert.equal(state.detail.information.id, second); assert.equal(state.error, ''); loader.dispose();
});
test('404 is distinct from connectivity failure; retry clears stale data and can recover', async () => {
  let calls = 0, state;
  const loader = createDetailLoader(async () => {
    calls++; if (calls === 1) throw new ActivityReadError('unavailable', '活动不存在或已下架。');
    if (calls === 2) throw new ActivityReadError('network', '无法连接服务器');
    return detail();
  }, next => { state = next; });
  await loader.reload(first); assert.equal(state.errorKind, 'unavailable');
  await loader.reload(first); assert.equal(state.errorKind, 'network'); assert.equal(state.detail, null);
  await loader.reload(first); assert.equal(state.errorKind, null); assert.equal(state.detail.information.id, first); loader.dispose();
});
test('timeout terminates even a transport ignoring AbortSignal and ignores its eventual result', async () => {
  const pending = deferred(); let state;
  const loader = createDetailLoader(() => pending.promise, next => { state = next; }, 8);
  await loader.reload(first); assert.equal(state.errorKind, 'timeout'); assert.equal(state.loading, false);
  pending.resolve(detail()); await Promise.resolve(); assert.equal(state.detail, null); loader.dispose();
});
test('invalid links never request data; disposing suppresses results and errors', async () => {
  let calls = 0, updates = 0; const pending = deferred();
  const loader = createDetailLoader(() => { calls++; return pending.promise; }, () => { updates++; });
  await loader.reload('lecture-demo'); assert.equal(calls, 0);
  const running = loader.reload(first); const before = updates; loader.dispose();
  pending.resolve(detail()); await running; assert.equal(updates, before);
});
test('map return restores a detached snapshot only for the original history entry, once', () => {
  const store = createBrowseContext();
  const context = { mode: '2d', floor: 3, radius: 500, keyword: '讲座', planView: { center: [2, 3], scale: 1.2 }, drawerScroll: 120 };
  store.save(4, context); context.planView.center[0] = 99;
  assert.equal(store.take(4).planView.center[0], 2); assert.equal(store.take(4), null);
  store.save(4, context); assert.equal(store.take(5), null); assert.equal(store.take(4), null);
  store.save(undefined, context); assert.equal(store.take(undefined), null);
});
