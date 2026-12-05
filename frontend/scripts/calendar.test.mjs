import test from 'node:test';
import assert from 'node:assert/strict';
import { occursOn, timeLabel, weekPlacement } from '../src/pages/calendar/time.ts';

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
  assert.equal(weekPlacement(item, '2026-12-05'), 'floating');
  assert.equal(weekPlacement(item, '2026-12-06'), 'floating');
  assert.equal(weekPlacement(item, '2026-12-07'), null);
  assert.equal(weekPlacement({ ...item, activity_end_at: '2026-12-05T16:00:00Z' }, '2026-12-05'), 'timed');
  assert.equal(weekPlacement({ ...item, activity_end_at: '2026-12-05T16:00:00Z' }, '2026-12-06'), null);
});

test('an unknown start clock and known midnight end still cover intermediate dates', () => {
  const item = { ...dateOnly, activity_end_at: '2026-12-06T16:00:00Z' };
  assert.equal(occursOn(item, '2026-12-06'), true);
  assert.equal(occursOn(item, '2026-12-07'), false);
  assert.equal(weekPlacement(item, '2026-12-06'), 'floating');
  assert.match(timeLabel(item), /开始时刻未提供.*2026-12-07 00:00/);
});
