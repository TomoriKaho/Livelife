import { personalRequest } from './personalization';

export const feedbackStatuses = { pending: '待处理', processing: '处理中', resolved: '已解决', closed: '已关闭' };
export interface FeedbackDetail {
  id: string; content: string; submitted_at: string; status: keyof typeof feedbackStatuses;
  public_note: string | null; updated_at: string | null;
}
export interface FeedbackPage { items: FeedbackDetail[]; next_offset: number | null }
export const feedbackId = (id: unknown): id is string => typeof id === 'string' && /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i.test(id);
export function validFeedback(item: FeedbackDetail) {
  return item && feedbackId(item.id) && typeof item.content === 'string'
    && typeof item.submitted_at === 'string' && Number.isFinite(Date.parse(item.submitted_at))
    && Object.hasOwn(feedbackStatuses, item.status)
    && (item.public_note === null || typeof item.public_note === 'string')
    && (item.updated_at === null || typeof item.updated_at === 'string' && Number.isFinite(Date.parse(item.updated_at)));
}
export const feedbackHistoryDriver = {
  async page(offset: number) {
    const result = await personalRequest<FeedbackPage>(`/feedback?limit=20&offset=${offset}`);
    if (!result || !Array.isArray(result.items) || !result.items.every(validFeedback)
      || (result.next_offset !== null && (!Number.isInteger(result.next_offset) || result.next_offset <= offset))) throw new Error('反馈列表格式无效，请重新加载。');
    return result;
  },
  async detail(id: string) {
    if (!feedbackId(id)) throw new Error('反馈编号无效。');
    const result = await personalRequest<FeedbackDetail>(`/feedback/${id}`);
    if (!validFeedback(result) || result.id !== id) throw new Error('反馈详情格式无效，请重试。');
    return result;
  },
};
