import { reactive } from 'vue';
import { onAuthSessionChange, readAuthToken } from '../api/auth';
import { personalRequest, type Preferences } from '../api/personalization';

export const identityOptions = [
  { id: 'unspecified', label: '暂不填写' }, { id: 'undergraduate', label: '本科生' }, { id: 'postgraduate', label: '研究生' },
  { id: 'staff', label: '教职工' }, { id: 'alumni', label: '校友' }, { id: 'visitor', label: '访客' },
];
export const defaultPreferences = (): Preferences => ({ identity: 'unspecified', personalized: true, direction: 'interest', use_identity: true,
  use_interests: true, reminders: false, recommendations: false, advance_minutes: 30, quiet: false, onboarding_completed: false });
export const preferenceState = reactive({ value: defaultPreferences(), loaded: false, loading: false, error: '', revision: 0 });
let generation = 0;
let pendingRead: Promise<Preferences | null> | null = null;
let pendingWrite: Promise<Preferences> | null = null;
onAuthSessionChange(() => { generation++; pendingRead = pendingWrite = null; Object.assign(preferenceState, { value: defaultPreferences(), loaded: false, loading: false, error: '', revision: preferenceState.revision + 1 }); });
export async function refreshPreferences() {
  if (!readAuthToken()) return null;
  if (pendingWrite) return pendingWrite.catch(() => null);
  if (pendingRead) return pendingRead;
  const current = ++generation;
  preferenceState.loading = true; preferenceState.error = '';
  const work = read(current);
  pendingRead = work;
  try { return await work; } finally { if (pendingRead === work) pendingRead = null; }
}
async function read(current: number) {
  try {
    const value = await personalRequest<Preferences>('/preferences/me');
    if (current !== generation) return null;
    preferenceState.value = value; preferenceState.loaded = true; preferenceState.revision++;
    return value;
  } catch (error) { if (current === generation) preferenceState.error = error instanceof Error ? error.message : '无法读取偏好。'; return null; }
  finally { if (current === generation) preferenceState.loading = false; }
}
export async function savePreferences(patch: Partial<Preferences> & { interests?: string[] }) {
  if (pendingWrite) throw new Error('设置正在保存，请稍后重试。');
  const current = ++generation;
  pendingRead = null;
  preferenceState.loading = false;
  const work = personalRequest<Preferences>('/preferences/me', 'PATCH', patch).then(value => {
    if (current !== generation) throw new Error('账号或偏好已变更，请重新加载后保存。');
    preferenceState.value = value; preferenceState.loaded = true; preferenceState.error = ''; preferenceState.revision++;
    return value;
  });
  pendingWrite = work;
  try { return await work; } finally { if (pendingWrite === work) pendingWrite = null; }
}
