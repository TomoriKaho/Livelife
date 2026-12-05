import { checkAndroidStatus } from '../platform/android-config';
import { previewState } from '../platform/runtime-config';
import { getApiBaseUrl } from '../platform/web';

export interface ActivityInformation {
  id: string; title: string | null; content: string; platform: string; source_name: string | null;
  source_url: string | null; fetched_at: string; published_at: string | null; processed_at: string;
  activity_date: string | null; activity_end_date: string | null; activity_all_day: boolean;
  activity_start_at: string | null; activity_end_at: string | null; activity_location: string | null;
  activity_status: string; activity_revision: number;
  place: { name: string; building_id: string | null } | null;
}
export interface ActivityDetail {
  information: ActivityInformation; attendance: string; registration_text: string | null;
  changes: { revision: number; announced_at: string; reason: string; evidence: { source_url: string | null; change_quote: string }; before: Record<string, unknown>; after: Record<string, unknown> }[];
}
export const activityLabels: Record<string, string> = { scheduled: '', cancelled: '已取消', postponed: '延期 · 日期待定', rescheduled: '已改期', relocated: '地点已变更' };
export const safeSource = (url: unknown): url is string => typeof url === 'string' && /^https?:\/\//i.test(url);
function validDetail(value: ActivityDetail) {
  const i = value?.information;
  return i && /^[0-9a-f-]{36}$/i.test(i.id) && typeof i.content === 'string'
    && typeof i.platform === 'string' && (i.title === null || typeof i.title === 'string')
    && Object.hasOwn(activityLabels, i.activity_status) && Number.isInteger(i.activity_revision)
    && [i.activity_date, i.activity_end_date].every(v => v === null || /^\d{4}-\d{2}-\d{2}$/.test(v))
    && [i.activity_start_at, i.activity_end_at].every(v => v === null || Number.isFinite(Date.parse(v)))
    && typeof i.activity_all_day === 'boolean' && (i.activity_location === null || typeof i.activity_location === 'string')
    && Array.isArray(value.changes) && value.changes.every(c => typeof c.reason === 'string' && typeof c.evidence?.change_quote === 'string');
}
async function request(path: string, signal: AbortSignal) {
  await checkAndroidStatus();
  if (previewState.enabled && !previewState.config) throw new Error(previewState.error || '测试配置不可用。');
  const response = await fetch(`${getApiBaseUrl().replace(/\/+$/, '')}/content/${path}`, { signal, headers: { Accept: 'application/json' } });
  const expected = previewState.enabled ? previewState.config : null;
  const sha = response.headers.get('X-Livelife-Backend-SHA');
  if (previewState.enabled && (!expected || !sha || !/^[0-9a-f]{40}$/.test(sha) || (expected.backend_mode !== 'staging' && sha !== expected.backend_sha))) throw new Error('响应后端版本与测试配置不符。');
  if (response.status === 404) throw new Error('活动不存在或已不可用。');
  if (response.status === 503) throw new Error('后端数据库尚未启用。');
  if (!response.ok) throw new Error(`活动读取失败（HTTP ${response.status}）。`);
  return response.json();
}
export async function fetchActivity(id: string, signal: AbortSignal): Promise<ActivityDetail> {
  const value = await request(`activities/${encodeURIComponent(id)}`, signal);
  if (!validDetail(value)) throw new Error('活动详情格式不正确。');
  return value;
}
export async function fetchCalendar(start: string, end: string, signal: AbortSignal, undated = false): Promise<ActivityDetail[]> {
  const items = new Map<string, ActivityDetail>(); let offset = 0;
  for (let page = 0; page < 100; page++) {
    const params = new URLSearchParams({ start, end, undated: String(undated), limit: '100', offset: String(offset) });
    const value = await request(`calendar?${params}`, signal);
    if (!Array.isArray(value?.items) || !value.items.every(validDetail)
      || (value.next_offset !== null && (!Number.isInteger(value.next_offset) || value.next_offset <= offset))) throw new Error('日历响应格式不正确。');
    for (const detail of value.items as ActivityDetail[]) items.set(detail.information.id, detail);
    if (value.next_offset === null) return [...items.values()];
    offset = value.next_offset;
  }
  throw new Error('活动数量超过查询上限，请缩小范围或联系维护者。');
}
