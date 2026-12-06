import test from 'node:test';
import assert from 'node:assert/strict';
import { createReminderScheduler } from '../src/platform/reminder-scheduler.ts';
import { validateReminderPlan } from '../src/platform/reminder-plan.ts';

const owner = '00000000-0000-4000-8000-000000000001', activity = '00000000-0000-4000-8000-000000000002';
const now = Date.parse('2026-12-06T02:00:00Z');
const item = { id: 1, activity_id: activity, title: '合成活动', body: '收藏活动即将开始', at: '2026-12-06T03:30:00Z', start_at: '2026-12-06T04:00:00Z', revision: 0 };
const plan = (items = [item]) => ({ owner, items, as_of: new Date(now).toISOString(), limited: false, remote_push_available: false });
function fixture(overrides = {}, clock = () => now) {
  const pending = new Map(); let token = 'a', permission = true, schedules = 0, cancellations = [];
  const driver = {
    pending: async () => [...pending.values()], permission: async () => permission,
    cancel: async ids => { cancellations.push(...ids); for (const id of ids) pending.delete(id); },
    schedule: async items => { schedules++; for (const value of items) pending.set(value.id, value); },
    clearDelivered: async () => {}, ...overrides,
  };
  return { scheduler: createReminderScheduler(driver, () => token, clock), pending, driver,
    setToken: value => { token = value; }, deny: () => { permission = false; },
    get schedules() { return schedules; }, get cancellations() { return cancellations; } };
}
const deferred = () => { let resolve; const promise = new Promise(r => { resolve = r; }); return { promise, resolve }; };

test('foreground sync keeps a delayed inexact alarm, never replays delivery, and expires it at activity start', async () => {
  let clock = now;
  const f = fixture({}, () => clock);
  await f.scheduler.apply(plan(), 'a');
  clock = Date.parse(item.at) + 30000;
  await f.scheduler.apply(plan(), 'a');
  assert.equal(f.pending.size, 1); assert.equal(f.schedules, 1);
  const delayed = f.pending.get(item.id);
  f.pending.clear(); // A delivered/removed alarm may no longer have a pending entry.
  await f.scheduler.apply(plan(), 'a');
  assert.equal(f.pending.size, 0); assert.equal(f.schedules, 1);
  f.pending.set(item.id, delayed);
  clock = Date.parse(item.start_at);
  await f.scheduler.apply(plan(), 'a');
  assert.equal(f.pending.size, 0);
});

test('repeated sync is idempotent; changed activity revision reschedules the same stable alarm ID', async () => {
  const f = fixture();
  assert.equal(await f.scheduler.apply(plan(), 'a'), 'synced');
  assert.equal(await f.scheduler.apply(plan(), 'a'), 'synced');
  assert.equal(f.schedules, 1);
  await f.scheduler.apply(plan([{ ...item, revision: 1, at: '2026-12-06T03:45:00Z' }]), 'a');
  assert.equal(f.schedules, 2); assert.deepEqual(f.cancellations, [1]);
  assert.equal(f.pending.get(1).isExactNotification, false);
});
test('unfavorite/cancellation/quiet suppression removes old alarms and preserves other notification kinds', async () => {
  const f = fixture(); f.pending.set(42, { id: 42, extra: { livelife: 'other-feature' } });
  await f.scheduler.apply(plan(), 'a'); await f.scheduler.apply(plan([]), 'a');
  assert.deepEqual([...f.pending.keys()], [42]);
});
test('permission denial clears pending reminders without trying to schedule or request OS permission', async () => {
  const f = fixture(); await f.scheduler.apply(plan(), 'a'); f.deny();
  assert.equal(await f.scheduler.apply(plan(), 'a'), 'permission-denied');
  assert.equal(f.pending.size, 0); assert.equal(f.schedules, 1);
});
test('malformed IDs, duplicate alarms or invented time ranges reject the whole plan before OS writes', () => {
  for (const value of [plan([{ ...item, id: -1 }]), plan([item, item]), plan([{ ...item, at: item.start_at }]), plan([{ ...item, at: 'bad' }])]) assert.throws(() => validateReminderPlan(value));
});
test('logout while an OS schedule is pending cancels its late result and cannot leak into another account', async () => {
  const scheduled = deferred(), started = deferred();
  const f = fixture(); const original = f.driver.schedule;
  f.driver.schedule = async items => { started.resolve(); await scheduled.promise; await original(items); };
  const first = f.scheduler.apply(plan(), 'a'); await started.promise;
  f.setToken('b'); const cleared = f.scheduler.clear(); scheduled.resolve();
  assert.equal(await first, 'stale'); await cleared; assert.equal(f.pending.size, 0);
});
test('a newer sync supersedes a slow older plan before it can schedule alarms', async () => {
  const gate = deferred(), started = deferred(); let calls = 0;
  const f = fixture({ permission: async () => { if (++calls === 1) { started.resolve(); await gate.promise; } return true; } });
  const old = f.scheduler.apply(plan(), 'a'); await started.promise;
  const current = f.scheduler.apply(plan([]), 'a'); gate.resolve();
  assert.equal(await old, 'stale'); assert.equal(await current, 'synced'); assert.equal(f.pending.size, 0);
});
