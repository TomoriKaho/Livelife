export interface ActivityInformation {
  id: string; title: string | null; content: string; platform: string; source_name: string | null;
  source_url: string | null; fetched_at: string; published_at: string | null; processed_at: string;
  activity_date: string | null; activity_end_date: string | null; activity_all_day: boolean;
  activity_start_at: string | null; activity_end_at: string | null; activity_location: string | null;
  activity_status: string; activity_revision: number;
  place: { name: string; building_id: string | null } | null;
  location_resolution?: { room: string | null; floor: string | null } | null;
}
export type CalendarInformation = Pick<ActivityInformation,
  'id' | 'title' | 'platform' | 'source_name' | 'activity_date' | 'activity_end_date' | 'activity_all_day'
  | 'activity_start_at' | 'activity_end_at' | 'activity_location' | 'activity_status' | 'place'>;
export interface CalendarSummary {
  information: CalendarInformation;
  attendance: string;
}
export interface ActivityDetail {
  information: ActivityInformation; attendance: string; registration_text: string | null;
  sources: { article_id: string; platform: string; source_url: string | null; title: string | null }[];
  changes: { revision: number; announced_at: string; processed_at: string; reason: string;
    evidence: { source_url: string | null; change_quote: string }; before: Record<string, unknown>; after: Record<string, unknown> }[];
}
export const activityLabels: Record<string, string> = { scheduled: '', cancelled: '已取消', postponed: '延期 · 日期待定', rescheduled: '已改期', relocated: '地点已变更' };
export type ActivityErrorKind = 'invalid-link' | 'unavailable' | 'network' | 'timeout' | 'service' | 'response';
export class ActivityReadError extends Error {
  kind: ActivityErrorKind;
  status?: number;
  constructor(kind: ActivityErrorKind, message: string, status?: number) {
    super(message); this.name = 'ActivityReadError'; this.kind = kind; this.status = status;
  }
}
export const isTransientActivityStatus = (status?: number) => [408, 502, 503, 504].includes(status ?? 0);
export const isActivityId = (value: unknown): value is string => typeof value === 'string'
  && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value);
export function activityDetailRoute(item: { id: string }) { return { path: '/detail', query: { id: item.id } }; }
export function activityLocationLabel(detail: CalendarSummary) {
  const item = detail.information;
  return item.activity_location || item.place?.name || (detail.attendance === 'online' ? '线上活动（未提供具体平台）' : '地点待确认');
}
export function activityMapSummary(detail: ActivityDetail) {
  const item = detail.information;
  return { id: item.id, title: item.title || '未提供标题', platform: item.platform, source_name: item.source_name,
    source_url: safeSource(item.source_url) ? item.source_url : null, start_at: item.activity_start_at, end_at: item.activity_end_at,
    activity_date: item.activity_date, activity_end_date: item.activity_end_date, activity_all_day: item.activity_all_day,
    activity_start_at: item.activity_start_at, activity_end_at: item.activity_end_at,
    location: activityLocationLabel(detail), building: item.place?.building_id || null,
    location_resolution: item.location_resolution, activity_status: item.activity_status, activity_revision: item.activity_revision,
    summary: item.content.split('\n[活动变更依据]\n', 1)[0].slice(0, 300) };
}
export function safeSource(value: unknown): value is string {
  if (typeof value !== 'string' || !/^https?:\/\//i.test(value) || /[\u0000-\u0020\u007f]/.test(value)) return false;
  try { const url = new URL(value); return ['http:', 'https:'].includes(url.protocol) && Boolean(url.hostname); }
  catch { return false; }
}
const record = (value: unknown): value is Record<string, unknown> => Boolean(value) && typeof value === 'object' && !Array.isArray(value);
const nullableText = (value: unknown) => value === null || typeof value === 'string';
const instant = (value: unknown): value is string => typeof value === 'string'
  && /T.*(?:Z|[+-]\d{2}:\d{2})$/i.test(value) && Number.isFinite(Date.parse(value));
const day = (value: unknown) => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)
  && Number.isFinite(Date.parse(value)) && new Date(value).toISOString().slice(0, 10) === value;
export function validCalendarSummary(value: unknown): value is CalendarSummary {
  if (!record(value) || !record(value.information)) return false;
  const i = value.information;
  return isActivityId(i.id) && typeof i.platform === 'string'
    && [i.title, i.source_name, i.activity_location].every(nullableText)
    && typeof i.activity_status === 'string' && Object.hasOwn(activityLabels, i.activity_status)
    && [i.activity_date, i.activity_end_date].every(v => v === null || day(v))
    && [i.activity_start_at, i.activity_end_at].every(v => v === null || instant(v))
    && typeof i.activity_all_day === 'boolean'
    && (i.place === null || record(i.place) && typeof i.place.name === 'string' && nullableText(i.place.building_id))
    && ['offline', 'online', 'hybrid', 'unknown'].includes(String(value.attendance));
}
export function validDetail(value: unknown): value is ActivityDetail {
  if (!record(value) || !record(value.information)) return false;
  const i = value.information;
  return validCalendarSummary(value) && typeof i.content === 'string' && nullableText(i.source_url)
    && Number.isInteger(i.activity_revision) && Number(i.activity_revision) >= 0
    && (i.published_at === null || instant(i.published_at)) && [i.fetched_at, i.processed_at].every(instant)
    && nullableText(value.registration_text)
    && Array.isArray(value.sources) && value.sources.every(s => record(s) && isActivityId(s.article_id)
      && typeof s.platform === 'string' && nullableText(s.title) && nullableText(s.source_url))
    && Array.isArray(value.changes) && value.changes.every(c => record(c) && Number.isInteger(c.revision)
      && instant(c.announced_at) && instant(c.processed_at) && typeof c.reason === 'string'
      && record(c.before) && record(c.after) && record(c.evidence)
      && typeof c.evidence.change_quote === 'string' && nullableText(c.evidence.source_url));
}
