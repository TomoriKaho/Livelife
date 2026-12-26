import { authState, clearSession, holdUntilConfirmed, readAuthToken } from './auth';
import { getApiBaseUrl } from '../platform/web';
import { checkAndroidStatus } from '../platform/android-config';
import { previewState } from '../platform/runtime-config';

export interface Preferences {
  identity: string; personalized: boolean; direction: 'interest' | 'explore'; use_identity: boolean; use_interests: boolean;
  reminders: boolean; recommendations: boolean; advance_minutes: 15 | 30 | 60; quiet: boolean; onboarding_completed: boolean;
}
export interface Recommendation {
  id: string; kind: 'activity' | 'article'; title: string | null; excerpt: string; platform: string;
  source_url: string | null; source_name: string | null; reasons: string[]; classification: 'agent' | 'general';
  activity_status: string; activity_date: string | null; activity_start_at: string | null; activity_location: string | null;
}
export interface RecommendationPage { items: Recommendation[]; next_offset: number | null; mode: string; degraded: boolean; notice: string }
export interface Reminder { id: number; activity_id: string; title: string; body: string; at: string; start_at: string; revision: number }
export interface ReminderPlan { owner: string; items: Reminder[]; as_of: string; limited: boolean; remote_push_available: false }
export interface Notice { id: number; activity_id: string; title: string; body: string; kind: string; created_at: string; read: boolean; target_kind: string; source_url: string | null }
export interface Inbox { items: Notice[]; unread: number; next_offset: number | null }

export async function personalRequest<T>(path: string, method = 'GET', body?: unknown, anonymous = false): Promise<T> {
  const token = readAuthToken();
  const revision = authState.revision;
  const sameSession = () => token === readAuthToken() && revision === authState.revision;
  if (!anonymous && !token) throw new Error('请先登录，再使用此功能。');
  if (!anonymous) await holdUntilConfirmed();
  await checkAndroidStatus();
  if (!sameSession()) throw new Error('登录账号已变更，请重新加载。');
  if (previewState.enabled && !previewState.config) throw new Error(previewState.error || '测试配置不可用。');
  const controller = new AbortController(), timeout = setTimeout(() => controller.abort(), 10000);
  try {
    const response = await fetch(`${getApiBaseUrl().replace(/\/+$/, '')}${path}`, { method, signal: controller.signal,
      headers: { Accept: 'application/json', ...(body === undefined ? {} : { 'Content-Type': 'application/json' }), ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }) });
    if (!sameSession()) throw new Error('登录账号已变更，请重新加载。');
    const expected = previewState.enabled ? previewState.config : null, sha = response.headers.get('X-Livelife-Backend-SHA');
    if (previewState.enabled && (!expected || !sha || !/^[0-9a-f]{40}$/.test(sha) || expected.backend_mode !== 'staging' && expected.backend_sha !== sha)) throw new Error('后端版本与测试配置不符。');
    if (response.status === 401) { if (sameSession()) clearSession(); throw new Error('登录已失效，请重新登录。'); }
    if (response.status === 503) throw new Error('服务暂不可用，请稍后重试。');
    if (!response.ok) throw new Error(response.status === 422 ? '设置无效，请检查选项后重试。' : `操作失败（HTTP ${response.status}），请重试。`);
    const data = response.status === 204 ? undefined as T : await response.json() as T;
    if (!sameSession()) throw new Error('登录账号已变更，请重新加载。');
    return data;
  } catch (error) {
    if (controller.signal.aborted) throw new Error('请求超时，请重试。');
    if (error instanceof TypeError) throw new Error('无法连接服务器，请检查网络后重试。');
    throw error;
  } finally { clearTimeout(timeout); }
}
