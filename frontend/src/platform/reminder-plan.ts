import type { ReminderPlan } from '../api/personalization.ts';

export function validateReminderPlan(plan: ReminderPlan) {
  if (!plan || !/^[0-9a-f-]{36}$/i.test(plan.owner) || !Array.isArray(plan.items) || plan.items.length > 50) throw new Error('提醒计划格式无效。');
  const seen = new Set<number>();
  for (const item of plan.items) {
    if (!Number.isInteger(item.id) || item.id <= 0 || item.id > 2147483647 || seen.has(item.id)
      || !/^[0-9a-f-]{36}$/i.test(item.activity_id) || typeof item.title !== 'string' || typeof item.body !== 'string'
      || !Number.isFinite(Date.parse(item.at)) || !Number.isFinite(Date.parse(item.start_at))
      || Date.parse(item.at) >= Date.parse(item.start_at) || !Number.isInteger(item.revision)) throw new Error('提醒计划格式无效。');
    seen.add(item.id);
  }
  return plan.items;
}
export const reminderFingerprint = (owner: string, item: ReminderPlan['items'][number]) => JSON.stringify([owner, item.activity_id, item.revision, item.at, item.title, item.body]);
