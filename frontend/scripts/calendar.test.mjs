import test from 'node:test';
import { loadCalendarPages } from '../src/api/calendar-pages.ts';
import { ActivityReadError } from '../src/api/activity-contract.ts';
import assert from 'node:assert/strict';
import { occursOn, timeLabel, gridPlacement } from '../src/pages/calendar/time.ts';

const dateOnly = { activity_status: 'scheduled', activity_date: '2026-12-05', activity_end_date: null, activity_start_at: null, activity_end_at: null, activity_all_day: false };
test('date-only is neither a midnight appointment nor an inferred all-day event', () => {
  assert.equal(occursOn(dateOnly, '2026-12-05'), true);
  assert.equal(occursOn(dateOnly, '2026-12-06'), false);
  assert.match(timeLabel(dateOnly), /具体时间未提供/);
  assert.match(timeLabel({ ...dateOnly, activity_all_day: true }), /全天/);
});
test('date ranges include the last date and remain independent of browser timezone', () => {
  const item = { ...dateOnly, activity_end_date: '2026-12-07' };
  assert.equal(occursOn(item, '2026-12-07'), true);
  assert.equal(occursOn(item, '2026-12-08'), false);
});
test('clock intervals cross Beijing midnight, with exclusive end and no inferred missing end', () => {
  const item = { ...dateOnly, activity_start_at: '2026-12-05T15:30:00Z', activity_end_at: '2026-12-05T16:30:00Z' };
  assert.equal(occursOn(item, '2026-12-05'), true);
  assert.equal(occursOn(item, '2026-12-06'), true);
  assert.equal(occursOn({ ...item, activity_end_at: '2026-12-05T16:00:00Z' }, '2026-12-06'), false);
  assert.equal(occursOn({ ...item, activity_end_at: null }, '2026-12-06'), false);
  assert.match(timeLabel({ ...item, activity_end_at: null }), /23:30（结束时间未知）/);
});
test('cancelled events retain their original date; postponed events do not occupy old dates', () => {
  assert.equal(occursOn({ ...dateOnly, activity_status: 'cancelled' }, '2026-12-05'), true);
  assert.equal(occursOn({ ...dateOnly, activity_status: 'postponed' }, '2026-12-05'), false);
});

test('a known end date still covers later days when the start clock is known', () => {
  const item = { ...dateOnly, activity_start_at: '2026-12-05T02:00:00Z', activity_end_date: '2026-12-07' };
  for (const key of ['2026-12-05', '2026-12-06', '2026-12-07']) assert.equal(occursOn(item, key), true);
  assert.equal(occursOn(item, '2026-12-08'), false);
  assert.match(timeLabel(item), /至 2026-12-07（结束时刻未提供）/);
});

test('cross-day events occupy only the floating row, including their first day', () => {
  const item = { ...dateOnly, activity_start_at: '2026-12-05T15:30:00Z', activity_end_at: '2026-12-05T16:30:00Z' };
  assert.equal(gridPlacement(item, '2026-12-05'), 'floating');
  assert.equal(gridPlacement(item, '2026-12-06'), 'floating');
  assert.equal(gridPlacement(item, '2026-12-07'), null);
  assert.equal(gridPlacement({ ...item, activity_end_at: '2026-12-05T16:00:00Z' }, '2026-12-05'), 'timed');
  assert.equal(gridPlacement({ ...item, activity_end_at: '2026-12-05T16:00:00Z' }, '2026-12-06'), null);
});

test('an unknown start clock and known midnight end still cover intermediate dates', () => {
  const item = { ...dateOnly, activity_end_at: '2026-12-06T16:00:00Z' };
  assert.equal(occursOn(item, '2026-12-06'), true);
  assert.equal(occursOn(item, '2026-12-07'), false);
  assert.equal(gridPlacement(item, '2026-12-06'), 'floating');
  assert.match(timeLabel(item), /开始时刻未提供.*2026-12-07 00:00/);
});

test('the grid marks the actual endpoints while the agenda includes every covered day', () => {
  const start = '2026-12-30', middle = '2026-12-31', last = '2027-01-01';
  const startTime = '2026-12-30T14:00:00Z', midnightEnd = '2027-01-01T16:00:00Z';
  for (const fields of [
    { activity_end_date: last },
    { activity_all_day: true, activity_end_date: last },
    { activity_start_at: startTime, activity_end_date: last },
    { activity_end_at: midnightEnd },
    { activity_start_at: startTime, activity_end_at: midnightEnd },
  ]) {
    const item = { ...dateOnly, ...fields, activity_date: start };
    assert.deepEqual([start, middle, last].map(day => occursOn(item, day)), [true, true, true]);
    assert.deepEqual([start, middle, last].map(day => gridPlacement(item, day)), ['floating', null, 'floating']);
    assert.equal(gridPlacement(item, '2026-12-29'), null);
    assert.equal(gridPlacement(item, '2027-01-02'), null);
  }
});

test('single-day and cancelled events keep their markers, while undated and postponed events have none', () => {
  const key = dateOnly.activity_date;
  assert.equal(gridPlacement(dateOnly, key), 'floating');
  assert.equal(gridPlacement({ ...dateOnly, activity_start_at: '2026-12-05T02:00:00Z' }, key), 'timed');
  assert.equal(gridPlacement({ ...dateOnly, activity_status: 'cancelled' }, key), 'floating');
  assert.equal(gridPlacement({ ...dateOnly, activity_status: 'postponed' }, key), null);
  assert.equal(gridPlacement({ ...dateOnly, activity_date: null }, key), null);
});

test('a transient failure on a later calendar page retries that offset and keeps earlier IDs', async () => {
  const calls = [];
  const row = (id) => ({ information: { ...dateOnly, id, title: '讲座', platform: 'wechat', source_name: null, activity_location: null, place: null }, attendance: 'unknown' });
  const first = row('11111111-1111-1111-1111-111111111111'), second = row('22222222-2222-2222-2222-222222222222');
  const result = await loadCalendarPages(async offset => {
    calls.push(offset);
    if (!offset) return { items: [first], next_offset: 1 };
    if (calls.length === 2) throw new ActivityReadError('service', 'Bad Gateway', 502);
    return { items: [first, second], next_offset: null };
  }, new AbortController().signal);
  assert.deepEqual(calls, [0, 1, 1]);
  assert.deepEqual(result, [first, second]);
});

test('a timed-out page can settle late without replacing the successful retry', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const attempts = [];
  const result = loadCalendarPages((offset, signal) => new Promise(resolve => {
    attempts.push({ offset, signal, resolve });
  }), new AbortController().signal);
  t.mock.timers.tick(15_000);
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(attempts.map(request => request.offset), [0, 0]);
  assert.equal(attempts[0].signal.aborted, true);
  attempts[0].resolve({ items: ['stale'], next_offset: null });
  attempts[1].resolve({ items: [], next_offset: null });
  assert.deepEqual(await result, []);
});

test('exhausted page timeouts end the load; navigating away cancels without retry', async () => {
  const aborted = signal => new Promise((_, reject) => signal.addEventListener('abort', () => reject(signal.reason), { once: true }));
  let attempts = 0;
  await assert.rejects(loadCalendarPages((_, signal) => {
    attempts++;
    return aborted(signal);
  }, new AbortController().signal, 5), error => error.kind === 'timeout');
  assert.equal(attempts, 2);

  const parent = new AbortController();
  attempts = 0;
  const pending = loadCalendarPages((_, signal) => { attempts++; return aborted(signal); }, parent.signal);
  parent.abort();
  await assert.rejects(pending, { name: 'AbortError' });
  assert.equal(attempts, 1);
});

test('an invalid calendar payload or a permanent HTTP error does not retry', async () => {
  for (const read of [() => ({ items: [{}], next_offset: null }), () => { throw new ActivityReadError('service', 'HTTP 422', 422); }]) {
    let calls = 0;
    await assert.rejects(loadCalendarPages(async () => { calls++; return read(); }, new AbortController().signal));
    assert.equal(calls, 1);
  }
});
