import { loadCalendarPages } from './calendar-pages';
import { checkAndroidStatus } from '../platform/android-config';
import { previewState } from '../platform/runtime-config';
import { getApiBaseUrl } from '../platform/web';
import { ActivityReadError, isActivityId, isTransientActivityStatus, validDetail, type ActivityDetail } from './activity-contract';
export { activityLabels, activityDetailRoute, activityLocationLabel, activityMapSummary, safeSource, ActivityReadError } from './activity-contract';
export type { ActivityInformation, ActivityDetail, CalendarInformation, CalendarSummary } from './activity-contract';

async function request(path: string, signal: AbortSignal) {
  await checkAndroidStatus();
  if (previewState.enabled && !previewState.config) throw new Error(previewState.error || '测试配置不可用。');
  let response: Response;
  try { response = await fetch(`${getApiBaseUrl().replace(/\/+$/, '')}/content/${path}`, { signal, headers: { Accept: 'application/json' } }); }
  catch (cause) { if (signal.aborted) throw cause; throw new ActivityReadError('network', '无法连接服务器，请检查网络后重试。'); }
  const expected = previewState.enabled ? previewState.config : null;
  const sha = response.headers.get('X-Livelife-Backend-SHA');
  // A gateway may fail before a backend can attach its version header.
  if (sha === null && isTransientActivityStatus(response.status)) {
    throw new ActivityReadError('service', `活动服务暂不可用（HTTP ${response.status}），请稍后重试。`, response.status);
  }
  if (previewState.enabled && (!expected || !sha || !/^[0-9a-f]{40}$/.test(sha) || (expected.backend_mode !== 'staging' && sha !== expected.backend_sha))) throw new Error('响应后端版本与测试配置不符。');
  if (response.status === 404) throw new ActivityReadError('unavailable', '活动不存在或已下架。');
  if (response.status === 503) throw new ActivityReadError('service', '活动服务暂不可用，请稍后重试。', response.status);
  if (!response.ok) throw new ActivityReadError('service', `活动读取失败（HTTP ${response.status}），请稍后重试。`, response.status);
  try { return await response.json(); }
  catch (cause) { if (signal.aborted) throw cause; throw new ActivityReadError('response', '活动响应格式不正确，请稍后重试。'); }
}
export async function fetchActivity(id: string, signal: AbortSignal): Promise<ActivityDetail> {
  if (!isActivityId(id)) throw new ActivityReadError('invalid-link', '请使用包含有效活动编号的链接。');
  const value = await request(`activities/${encodeURIComponent(id)}`, signal);
  if (!validDetail(value) || value.information.id.toLowerCase() !== id.toLowerCase()) throw new ActivityReadError('response', '活动详情格式不正确，请稍后重试。');
  return value;
}
export function fetchCalendar(start: string, end: string, signal: AbortSignal, undated = false) {
  return loadCalendarPages((offset, pageSignal) => {
    const params = new URLSearchParams({ start, end, undated: String(undated), summary: 'true', limit: '100', offset: String(offset) });
    return request(`calendar?${params}`, pageSignal);
  }, signal);
}
