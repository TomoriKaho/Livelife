import type { ActivityInformation } from '../../api/activities';

const day = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' });
const clock = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', hour12: false });
export const dayOf = (value: string) => day.format(new Date(value));
export const clockOf = (value: string) => clock.format(new Date(value));
export function occursOn(item: Pick<ActivityInformation, 'activity_status' | 'activity_date' | 'activity_end_date' | 'activity_start_at' | 'activity_end_at'>, key: string) {
  if (item.activity_status === 'postponed') return false;
  if (!item.activity_start_at) return Boolean(item.activity_date && item.activity_date <= key && (item.activity_end_date || item.activity_date) >= key);
  const start = Date.parse(`${key}T00:00:00+08:00`), end = start + 86400000;
  const at = Date.parse(item.activity_start_at);
  return at < end && (item.activity_end_at ? Date.parse(item.activity_end_at) > start : at >= start);
}
export function timeLabel(item: ActivityInformation) {
  if (item.activity_status === 'postponed') return '延期，新的活动日期待确认';
  if (!item.activity_start_at) return `${item.activity_date || '日期待定'}${item.activity_end_date && item.activity_end_date !== item.activity_date ? ` 至 ${item.activity_end_date}` : ''} · ${item.activity_all_day ? '全天' : '具体时间未提供'}`;
  const start = `${dayOf(item.activity_start_at)} ${clockOf(item.activity_start_at)}`;
  if (!item.activity_end_at) return `${start}（结束时间未知）`;
  return `${start} – ${dayOf(item.activity_end_at)} ${clockOf(item.activity_end_at)}`;
}
