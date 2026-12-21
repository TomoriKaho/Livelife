import { reactive } from 'vue';
import { androidState, checkAndroidStatus } from '../platform/android-config';
import { previewState } from '../platform/runtime-config';
import { getApiBaseUrl } from '../platform/web';

export interface AuthUser {
  id: string;
  email: string;
}

interface AuthSession {
  access_token: string;
  token_type: 'bearer';
  expires_in: number;
  user: AuthUser;
}

export type SessionPhase = 'anonymous' | 'verifying' | 'ready' | 'retryable';

export const authState = reactive<{ user: AuthUser | null; revision: number; phase: SessionPhase }>({
  user: null,
  revision: 0,
  phase: 'anonymous',
});

const sessionListeners = new Set<() => void>();
export function onAuthSessionChange(listener: () => void): () => void {
  sessionListeners.add(listener);
  return () => { sessionListeners.delete(listener); };
}

function invalidateIdentity(source: 'local' | 'storage'): void {
  sessionStorage.removeItem('livelife.agent.session.v1');
  sessionStorage.removeItem('livelife.agent.session.v2');
  sessionStorage.removeItem('livelife.agent.session.v3');
  authState.user = null;
  authState.phase = 'anonymous';
  authState.revision += 1;
  // 公共页也会在换号时同步通知，先让这些请求等待新凭据的验证。
  if (source === 'storage' && readAuthToken()) void restoreSession();
  for (const listener of sessionListeners) listener();
}

const TOKEN_KEY = 'livelife.auth.token';

function authStorageKey(): string | null {
  if (!previewState.enabled) return TOKEN_KEY;
  const config = previewState.config ?? androidState.config;
  if (!config) return null;
  const api = new URL(config.api_base_url);
  // New releases of the same branch share a database. Legacy SHA-only releases have their own.
  const databasePath = api.pathname.replace(/\/be-[0-9a-f]{40}-([0-9a-f]{32})\/$/, '/branch-$1/');
  return `${TOKEN_KEY}:${api.origin}${databasePath}`;
}

window.addEventListener('storage', event => {
  const key = authStorageKey();
  if (key && event.storageArea === localStorage && (event.key === key || event.key === null)) {
    invalidateIdentity('storage');
  }
});

/** 读取本地会话令牌；账户与个人资料模块共用同一存储键。 */
export function readAuthToken(): string | null {
  const key = authStorageKey();
  return key ? localStorage.getItem(key) || sessionStorage.getItem(key) : null;
}

/** 保存或清除本地会话令牌；“记住登录”写 localStorage，否则写 sessionStorage。 */
export function writeAuthToken(token: string | null, remember = false): void {
  const key = authStorageKey();
  if (key) {
    localStorage.removeItem(key);
    sessionStorage.removeItem(key);
    if (token) (remember ? localStorage : sessionStorage).setItem(key, token);
  } else if (token) {
    throw new Error('无法确认登录所属的测试环境，请刷新后重试。');
  }
  invalidateIdentity('local');
}

function readToken(): string | null {
  return readAuthToken();
}

function saveSession(data: AuthSession, remember: boolean): void {
  writeAuthToken(data.access_token, remember);
  authState.user = data.user;
  authState.phase = 'ready';
}

export function clearSession(): void {
  writeAuthToken(null);
}

export class AuthRateLimitError extends Error {
  readonly retryAfter: number;
  constructor(seconds: number) {
    super(`认证尝试过于频繁，请在 ${seconds} 秒后重试。`);
    this.retryAfter = seconds;
  }
}

let pendingRestore: {
  token: string | null;
  revision: number;
  promise: Promise<AuthUser | null>;
} | null = null;

/** 等待正在进行的确认。上次确认失败时拒绝其它账户请求并保留令牌。 */
export async function holdUntilConfirmed(): Promise<void> {
  if (authState.phase === 'verifying' && pendingRestore) await pendingRestore.promise;
  if (authState.phase === 'retryable' || authState.phase === 'verifying') {
    throw new Error('登录状态尚未确认，请重试。');
  }
}

async function request<T>(
  path: string,
  body?: unknown,
  authenticated = false,
  method?: 'GET' | 'POST' | 'DELETE',
): Promise<T> {
  const token = authenticated ? readToken() : null;
  const revision = authState.revision;
  const httpMethod = method ?? (body === undefined ? 'GET' : 'POST');
  const verifyingSession = httpMethod === 'GET' && path === '/auth/me';
  if (authenticated && !verifyingSession) await holdUntilConfirmed();
  await checkAndroidStatus();
  if (authenticated && (token !== readToken() || revision !== authState.revision)) throw new Error('登录状态已变更，请重试。');
  const headers: Record<string, string> = { Accept: 'application/json' };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (token) headers.Authorization = `Bearer ${token}`;
  const apiUrl = `${getApiBaseUrl().replace(/\/+$/, '')}${path}`;
  let response: Response;
  try {
    response = await fetch(apiUrl, {
      method: httpMethod,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(15_000),
    });
  } catch (error) {
    if (error instanceof Error && (error.name === 'AbortError' || error.name === 'TimeoutError')) {
      throw new Error('请求超时，请稍后重试。');
    }
    throw new Error('无法连接后端，请检查 API 地址和服务状态。');
  }
  const responseSha = response.headers.get('X-Livelife-Backend-SHA');
  if (previewState.enabled && previewState.config && (
    responseSha === null
    || !/^[0-9a-f]{40}$/.test(responseSha)
    || (previewState.config.backend_mode !== 'staging' && responseSha !== previewState.config.backend_sha)
  )) {
    throw new Error('响应后端版本与测试配置不符，请刷新配置并检查部署状态。');
  }
  if (response.status === 429) {
    const value = response.headers.get('Retry-After') || '';
    const seconds = /^\d+$/.test(value) ? Math.min(900, Math.max(1, Number(value))) : 60;
    throw new AuthRateLimitError(seconds);
  }
  if (response.status === 204) return undefined as T;
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    if (authenticated && response.status === 401 && token === readToken() && revision === authState.revision) clearSession();
    throw new Error(authError(data, response.status, path));
  }
  return data as T;
}

function authError(data: unknown, status: number, path: string): string {
  if (status === 403 && typeof data === 'object' && data !== null && 'detail' in data
    && data.detail === 'Test login is disabled') return '临时测试登录未启用，请填写校园邮箱和密码。';
  if (status === 400 && path === '/auth/me') return '密码错误，账号未注销。';
  if (status === 400 && path === '/auth/password') return '当前密码错误，密码未修改。';
  if (status === 422 && path === '/auth/password') return '新密码需为 10–128 位，且不能与当前密码相同。';
  if (status === 400) return '验证码错误或已过期，请重新获取。';
  if (status === 401) return '邮箱或密码错误，或登录状态已失效。';
  if (status === 409) return '该邮箱已注册，请直接登录。';
  if (status === 503) return '账号服务暂不可用，请检查数据库或邮件服务配置。';
  if (typeof data === 'object' && data !== null && 'detail' in data && Array.isArray(data.detail)) {
    const error = data.detail[0];
    const location = typeof error === 'object' && error !== null && 'loc' in error && Array.isArray(error.loc)
      ? error.loc.at(-1) : undefined;
    if (location === 'email') return '请输入有效的北大校园邮箱地址。';
    if (location === 'code') return '请输入 6 位邮箱验证码。';
    if (location === 'password') {
      return path.endsWith('/register') ? '密码长度需为 10–128 位。' : '密码不能超过 128 位。';
    }
    if (location === 'new_password') return '密码长度需为 10–128 位。';
    return '请检查填写内容后重试。';
  }
  return `请求失败（HTTP ${status}），请稍后重试。`;
}

export async function sendEmailCode(email: string): Promise<void> {
  await request('/auth/email-codes', { email });
}

export async function register(email: string, code: string, password: string): Promise<AuthUser> {
  const data = await request<AuthSession>('/auth/register', { email, code, password });
  saveSession(data, false);
  return data.user;
}

export async function login(email: string, password: string, remember: boolean): Promise<AuthUser> {
  const data = await request<AuthSession>('/auth/login', { email, password, remember });
  saveSession(data, remember);
  return data.user;
}

async function restoreOnce(token: string | null, revision: number): Promise<AuthUser | null> {
  if (!token) {
    authState.phase = 'anonymous';
    return null;
  }
  authState.phase = 'verifying';
  try {
    const user = await request<AuthUser>('/auth/me', undefined, true);
    if (token !== readToken() || revision !== authState.revision) return null;
    if (typeof user?.id !== 'string' || !user.id.trim() || typeof user.email !== 'string' || !user.email.trim()) {
      throw new Error('登录验证未返回有效的账户信息。');
    }
    authState.user = user;
    authState.phase = 'ready';
    return user;
  } catch {
    // request() clears only a confirmed 401. Network/configuration/5xx failures
    // must retain the credential so the page can retry restoring this session.
    if (token === readToken() && revision === authState.revision) {
      authState.phase = readToken() ? 'retryable' : 'anonymous';
    }
    return null;
  }
}

export function restoreSession(): Promise<AuthUser | null> {
  const token = readToken();
  const revision = authState.revision;
  if (pendingRestore && pendingRestore.token === token && pendingRestore.revision === revision) {
    return pendingRestore.promise;
  }
  const run = restoreOnce(token, revision).finally(() => {
    if (pendingRestore?.promise === run) pendingRestore = null;
  });
  pendingRestore = { token, revision, promise: run };
  return run;
}

export async function logout(): Promise<void> {
  const token = readToken();
  const revision = authState.revision;
  try {
    await request('/auth/logout', {}, true);
  } finally {
    if (token === readToken() && revision === authState.revision) clearSession();
  }
}

/** 修改密码：当前密码二次确认；成功后服务端撤销其他会话，当前登录保持不变。 */
export async function changePassword(currentPassword: string, newPassword: string): Promise<void> {
  await request('/auth/password', { current_password: currentPassword, new_password: newPassword }, true);
}

/** 忘记密码：请求重置验证码；响应保持泛化，不区分邮箱是否已注册。 */
export async function sendPasswordResetCode(email: string): Promise<void> {
  await request('/auth/password-reset/codes', { email });
}

/** 忘记密码：验证码校验通过后设置新密码，服务端撤销该账号全部会话。 */
export async function resetPassword(email: string, code: string, newPassword: string): Promise<void> {
  const token = readToken(), revision = authState.revision;
  await request('/auth/password-reset', { email, code, new_password: newPassword });
  if (token === readToken() && revision === authState.revision
    && authState.user?.email === email.trim().toLowerCase()) clearSession();
}

/** 注销账号：密码二次确认后删除账户，本地令牌随即清除。 */
export async function deleteAccount(password: string): Promise<void> {
  const token = readToken();
  const revision = authState.revision;
  await request('/auth/me', { password }, true, 'DELETE');
  if (token === readToken() && revision === authState.revision) clearSession();
}

export { safeReturnTo } from './auth-return';
