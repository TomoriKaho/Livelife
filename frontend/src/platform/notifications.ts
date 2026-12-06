import { ref } from 'vue';
import { Capacitor } from '@capacitor/core';
import { App } from '@capacitor/app';
import { LocalNotifications } from '@capacitor/local-notifications';
import { onAuthSessionChange, readAuthToken } from '../api/auth';
import { personalRequest, type ReminderPlan } from '../api/personalization';
import { validateReminderPlan } from './reminder-plan';
import { createReminderScheduler } from './reminder-scheduler';

export const notificationStatus = ref('网页仅提供应用内通知；Android 安装包可安排本地提醒。');
const native = () => Capacitor.getPlatform() === 'android';
let epoch = 0, syncGeneration = 0;
const scheduler = createReminderScheduler({
  pending: async () => native() ? (await LocalNotifications.getPending()).notifications : [],
  permission: async () => native() && (await LocalNotifications.checkPermissions()).display === 'granted',
  cancel: async ids => { if (native() && ids.length) await LocalNotifications.cancel({ notifications: ids.map(id => ({ id })) }); },
  schedule: async items => { if (native()) await LocalNotifications.schedule({ notifications: items }); },
  clearDelivered: async () => { if (native()) await LocalNotifications.removeAllDeliveredNotifications(); },
}, readAuthToken);
export function clearDeviceReminders() { epoch++; return scheduler.clear(); }
onAuthSessionChange(() => { void clearDeviceReminders().catch(() => { notificationStatus.value = '设备提醒清理失败，请打开应用重试。'; }); });
export async function requestReminderPermission() {
  if (!native()) { notificationStatus.value = '当前平台仅支持应用内通知。'; return false; }
  const result = await LocalNotifications.requestPermissions();
  notificationStatus.value = result.display === 'granted' ? '已获得系统通知权限；提醒时间可能受系统节电限制。' : '未获得系统通知权限，应用内通知仍可使用。';
  return result.display === 'granted';
}
export async function synchronizeNotifications() {
  const token = readAuthToken(), current = epoch, requestGeneration = ++syncGeneration;
  if (!token) return;
  const plan = await personalRequest<ReminderPlan>('/notifications/sync', 'POST');
  validateReminderPlan(plan);
  if (readAuthToken() !== token || current !== epoch || requestGeneration !== syncGeneration) return;
  if (!native()) return;
  const result = await scheduler.apply(plan, token);
  if (result === 'stale') return;
  notificationStatus.value = result === 'permission-denied' ? '系统通知未授权，应用内通知仍可使用。'
    : plan.limited ? '已安排最近 50 个提醒，后续活动需再次打开应用同步。' : '已同步本地提醒；系统节电或权限限制可能导致延迟。';
}
export function startNotificationSync(navigate: (id: string) => void) {
  const refresh = () => { if (!document.hidden) void synchronizeNotifications().catch(error => { notificationStatus.value = error instanceof Error ? error.message : '提醒同步失败，请稍后重试。'; }); };
  document.addEventListener('visibilitychange', refresh); window.addEventListener('focus', refresh);
  const interval = setInterval(refresh, 60000);
  const stopAuth = onAuthSessionChange(refresh);
  const listeners = native() ? [App.addListener('appStateChange', state => { if (state.isActive) refresh(); }),
    LocalNotifications.addListener('localNotificationActionPerformed', event => {
      const extra = event.notification.extra;
      // Never open another account's previously delivered notification.
      if (readAuthToken() && extra?.owner && /^[0-9a-f-]{36}$/i.test(extra.activity_id)) {
        void personalRequest<ReminderPlan>('/notifications/reminder-plan').then(plan => { if (plan.owner === extra.owner) navigate(extra.activity_id); }).catch(() => {});
      }
    })] : [];
  refresh();
  return () => { clearInterval(interval); stopAuth(); document.removeEventListener('visibilitychange', refresh); window.removeEventListener('focus', refresh); for (const pending of listeners) void pending.then(handle => handle.remove()); };
}
