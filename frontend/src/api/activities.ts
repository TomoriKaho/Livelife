import { checkAndroidStatus } from '../platform/android-config';
import { previewState } from '../platform/runtime-config';
import { getApiBaseUrl } from '../platform/web';
import { ActivityReadError, isActivityId, validDetail, type ActivityDetail } from './activity-contract';
export { activityLabels, activityDetailRoute, activityLocationLabel, activityMapSummary, safeSource, ActivityReadError } from './activity-contract';
export type { ActivityInformation, ActivityDetail } from './activity-contract';

async function request(path: string, signal: AbortSignal) {
  await checkAndroidStatus();
  if (previewState.enabled && !previewState.config) throw new Error(previewState.error || '测试配置不可用。');
  let response: Response;
  try { response = await fetch(`${getApiBaseUrl().replace(/\/+$/, '')}/content/${path}`, { signal, headers: { Accept: 'application/json' } }); }
  catch (cause) { if (signal.aborted) throw cause; throw new ActivityReadError('network', '无法连接服务器，请检查网络后重试。'); }
  const expected = previewState.enabled ? previewState.config : null;
  const sha = response.headers.get('X-Livelife-Backend-SHA');
  if (previewState.enabled && (!expected || !sha || !/^[0-9a-f]{40}$/.test(sha) || (expected.backend_mode !== 'staging' && sha !== expected.backend_sha))) throw new Error('响应后端版本与测试配置不符。');
  if (response.status === 404) throw new ActivityReadError('unavailable', '活动不存在或已下架。');
  if (response.status === 503) throw new ActivityReadError('service', '活动服务暂不可用，请稍后重试。');
  if (!response.ok) throw new ActivityReadError('service', `活动读取失败（HTTP ${response.status}），请稍后重试。`);
  try { return await response.json(); }
  catch (cause) { if (signal.aborted) throw cause; throw new ActivityReadError('response', '活动响应格式不正确，请稍后重试。'); }
}
export async function fetchActivity(id: string, signal: AbortSignal): Promise<ActivityDetail> {
  if (!isActivityId(id)) throw new ActivityReadError('invalid-link', '请使用包含有效活动编号的链接。');
  const value = await request(`activities/${encodeURIComponent(id)}`, signal);
  if (!validDetail(value) || value.information.id.toLowerCase() !== id.toLowerCase()) throw new ActivityReadError('response', '活动详情格式不正确，请稍后重试。');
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
