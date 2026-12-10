import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';
import * as vue from 'vue';
import * as time from '../src/pages/calendar/time.ts';

const code = ts.transpileModule(readFileSync(new URL('../src/pages/calendar/useCalendarActivities.ts', import.meta.url), 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const flush = () => new Promise(resolve => setImmediate(resolve));

function mount(t) {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'], now: Date.parse('2026-12-31T15:59:59.900Z') });
  const window = Object.assign(new EventTarget(), { setTimeout });
  const document = Object.assign(new EventTarget(), { hidden: false });
  const requests = [];
  const exports = {};
  let mounted, unmount;
  const scope = vue.effectScope();
  const start = vue.ref('2026-12-28'), end = vue.ref('2027-01-04'), undated = vue.ref(false);
  const today = vue.ref(time.dayOf(Date.now()));
  vm.runInNewContext(code, {
    exports, window, document, AbortController, Date, Error, setTimeout, clearTimeout,
    require(name) {
      if (name === 'vue') return { ...vue, onMounted: fn => { mounted = fn; }, onBeforeUnmount: fn => { unmount = fn; } };
      if (name === './time') return time;
      if (name === '../../platform/android-navigation') return { onNativeResume() {} };
      if (name === '../../api/activities') return {
        activityLocationLabel: () => '线上',
        fetchCalendar(start, end, signal, undated) {
          return new Promise((resolve, reject) => requests.push({ start, end, signal, undated, resolve, reject }));
        },
      };
      throw new Error(name);
    },
  });
  const data = scope.run(() => exports.useCalendarActivities(start, end, undated, today));
  mounted();
  t.after(() => { unmount(); scope.stop(); });
  return { data, window, document, requests, today, undated };
}
const detail = status => ({ information: { platform: 'campus', title: '讲座', activity_status: status, activity_date: '2026-12-31' } });

test('Beijing year rollover refreshes the same window, coalesces resume signals and handles clock changes', async t => {
  const { requests, today, data, window, document } = mount(t);
  requests[0].resolve([detail('scheduled')]);
  await flush();
  t.mock.timers.tick(100);
  assert.equal(today.value, '2027-01-01');
  t.mock.timers.tick(100);
  assert.equal(requests.length, 2);
  document.hidden = true;
  document.dispatchEvent(new Event('visibilitychange'));
  window.dispatchEvent(new Event('focus'));
  t.mock.timers.tick(200);
  assert.equal(requests.length, 2);
  document.hidden = false;
  document.dispatchEvent(new Event('visibilitychange'));
  window.dispatchEvent(new Event('focus'));
  t.mock.timers.tick(100);
  assert.equal(requests.length, 3);
  assert.equal(requests[2].start, '2026-12-28');
  assert.equal(requests[2].end, '2027-01-04');
  assert.equal(requests[1].signal.aborted, true);
  requests[2].resolve([detail('cancelled')]);
  await flush();
  requests[1].resolve([detail('scheduled')]);
  await flush();
  assert.equal(data.events.value[0].activity_status, 'cancelled');
  t.mock.timers.setTime(Date.parse('2027-01-31T16:00:00Z'));
  t.mock.timers.tick(60_000);
  assert.equal(today.value, '2027-02-01');
});

test('offline refresh retains its snapshot; a new scope clears it and ignores late responses', async t => {
  const { requests, data, window, undated } = mount(t);
  requests[0].resolve([detail('scheduled')]);
  await flush();
  const failed = data.reload();
  requests[1].reject(new Error('offline'));
  await failed;
  assert.equal(data.hasSnapshot.value, true);
  assert.equal(data.events.value.length, 1);
  assert.equal(data.error.value, 'offline');
  window.dispatchEvent(new Event('online'));
  t.mock.timers.tick(100);
  // Midnight and online notifications share a refresh.
  t.mock.timers.tick(100);
  const reconnect = requests.at(-1);
  undated.value = true;
  await vue.nextTick();
  assert.equal(data.events.value.length, 0);
  assert.equal(data.hasSnapshot.value, false);
  assert.equal(reconnect.signal.aborted, true);
  const pending = requests.at(-1);
  assert.equal(pending.undated, true);
  t.mock.timers.tick(10_000);
  // A slow page still has its own timeout and retry budget.
  assert.equal(data.loading.value, true);
  assert.equal(pending.signal.aborted, false);
  assert.equal(data.error.value, '');
  const retried = data.reload();
  assert.equal(pending.signal.aborted, true);
  pending.resolve([detail('scheduled')]);
  reconnect.reject(new Error('outdated'));
  await flush();
  assert.equal(data.loading.value, true);
  assert.equal(data.error.value, '');
  requests.at(-1).resolve([]);
  await retried;
  assert.equal(data.loading.value, false);
  assert.equal(data.hasSnapshot.value, true);
  assert.equal(data.events.value.length, 0);
});
