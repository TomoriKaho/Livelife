import test from 'node:test';
import assert from 'node:assert/strict';
import { occursOn, timeLabel } from '../src/pages/calendar/time.ts';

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
