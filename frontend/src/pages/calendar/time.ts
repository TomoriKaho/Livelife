import type { CalendarInformation } from '../../api/activities';

const day = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' });
const clock = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', hour12: false });
export const dayOf = (value: string | number) => day.format(new Date(value));
// Recheck the wall clock after manual changes as well as at Beijing midnight.
export function nextDayCheck(now: number) {
  const midnight = Date.parse(`${dayOf(now)}T00:00:00+08:00`) + 86_400_000;
  return Math.min(60_000, midnight - now);
}
export const clockOf = (value: string) => clock.format(new Date(value));
export function occursOn(item: Pick<CalendarInformation, 'activity_status' | 'activity_date' | 'activity_end_date' | 'activity_start_at' | 'activity_end_at'>, key: string) {
  if (item.activity_status === 'postponed') return false;
  const start = Date.parse(`${key}T00:00:00+08:00`), end = start + 86400000;
  if (!item.activity_start_at) return Boolean(item.activity_date && item.activity_date <= key && (item.activity_end_at ? Date.parse(item.activity_end_at) > start : (item.activity_end_date || item.activity_date) >= key));
  const at = Date.parse(item.activity_start_at);
  return at < end && (item.activity_end_at ? Date.parse(item.activity_end_at) > start : item.activity_end_date ? item.activity_end_date >= key : at >= start);
}
export function gridPlacement(item: Parameters<typeof occursOn>[0], key: string): 'floating' | 'timed' | null {
  if (item.activity_status === 'postponed') return null;
  const first = item.activity_start_at ? dayOf(item.activity_start_at) : item.activity_date;
  if (!first) return null;
  // The clock interval ends exclusively, while an explicit end date is inclusive.
  const last = item.activity_end_at ? dayOf(new Date(Date.parse(item.activity_end_at) - 1).toISOString()) : item.activity_end_date || first;
  if (key !== first && key !== last) return null;
  return item.activity_start_at && first === last ? 'timed' : 'floating';
}
export function timeLabel(item: CalendarInformation) {
  if (item.activity_status === 'postponed') return '延期，新的活动日期待确认';
  if (!item.activity_start_at && item.activity_end_at) return `${item.activity_date || '开始日期未知'}（开始时刻未提供）至 ${dayOf(item.activity_end_at)} ${clockOf(item.activity_end_at)}`;
  if (!item.activity_start_at) return `${item.activity_date || '日期待定'}${item.activity_end_date && item.activity_end_date !== item.activity_date ? ` 至 ${item.activity_end_date}` : ''} · ${item.activity_all_day ? '全天' : '具体时间未提供'}`;
  const start = `${dayOf(item.activity_start_at)} ${clockOf(item.activity_start_at)}`;
  if (!item.activity_end_at && item.activity_end_date) return `${start} 至 ${item.activity_end_date}（结束时刻未提供）`;
  if (!item.activity_end_at) return `${start}（结束时间未知）`;
  return `${start} – ${dayOf(item.activity_end_at)} ${clockOf(item.activity_end_at)}`;
}
