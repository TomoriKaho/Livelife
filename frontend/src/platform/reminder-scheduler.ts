import type { ReminderPlan } from '../api/personalization.ts';
import { reminderFingerprint, validateReminderPlan } from './reminder-plan.ts';

export interface PendingReminder { id: number; extra?: { livelife?: string; fingerprint?: string } }
export interface ScheduledReminder { id: number; title: string; body: string; isExactNotification: false;
  schedule: { at: Date }; extra: { livelife: string; owner: string; activity_id: string; fingerprint: string } }
export interface ReminderDriver {
  pending: () => Promise<PendingReminder[]>; permission: () => Promise<boolean>;
  cancel: (ids: number[]) => Promise<void>; schedule: (items: ScheduledReminder[]) => Promise<void>;
  clearDelivered: () => Promise<void>;
}
export function createReminderScheduler(driver: ReminderDriver, token: () => string | null, now = Date.now) {
  let version = 0, queue: Promise<unknown> = Promise.resolve();
  function serial<T>(work: () => Promise<T>): Promise<T> {
    const result = queue.catch(() => {}).then(work); queue = result; return result;
  }
  const owned = (items: PendingReminder[]) => items.filter(item => item.extra?.livelife === 'reminder');
  async function clearOwned() { const items = owned(await driver.pending()); if (items.length) await driver.cancel(items.map(item => item.id)); }
  return {
    clear() {
      version++;
      return serial(async () => { await clearOwned(); await driver.clearDelivered(); });
    },
    apply(plan: ReminderPlan, expectedToken: string) {
      validateReminderPlan(plan); // Reject the whole malformed plan before changing OS alarms.
      const current = ++version;
      const valid = () => current === version && token() === expectedToken;
      return serial(async () => {
        if (!valid()) return 'stale';
        const permission = await driver.permission();
        if (!valid()) return 'stale';
        if (!permission) { await clearOwned(); return 'permission-denied'; }
        const pending = owned(await driver.pending());
        if (!valid()) return 'stale';
        // Keep an existing inexact alarm after its due time until the activity starts.
        // Only future alarms may be newly scheduled: delivered alarms must not be replayed.
        const expected = new Map(plan.items.filter(item => Date.parse(item.start_at) > now()).map(item => [item.id, item]));
        const obsolete = pending.filter(item => !expected.has(item.id) || item.extra?.fingerprint !== reminderFingerprint(plan.owner, expected.get(item.id)!));
        if (obsolete.length) await driver.cancel(obsolete.map(item => item.id));
        if (!valid()) return 'stale';
        const unchanged = new Set(pending.filter(item => !obsolete.some(old => old.id === item.id)).map(item => item.id));
        const additions: ScheduledReminder[] = [...expected.values()].filter(item => !unchanged.has(item.id) && Date.parse(item.at) > now()).map(item => ({
          id: item.id, title: item.title, body: item.body, isExactNotification: false, schedule: { at: new Date(item.at) },
          extra: { livelife: 'reminder', owner: plan.owner, activity_id: item.activity_id, fingerprint: reminderFingerprint(plan.owner, item) },
        }));
        if (additions.length) await driver.schedule(additions);
        if (!valid()) { await clearOwned(); return 'stale'; }
        return 'synced';
      });
    },
  };
}
