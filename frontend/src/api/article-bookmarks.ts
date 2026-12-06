import { personalRequest } from './personalization';
import { safeSourceUrl } from './content';
import { validProcessing, type ContentProcessing } from './content-processing';

export interface ArticleBookmark {
  id: string; saved_at: string; available: boolean; title: string | null; platform: string;
  source_name: string | null; source_url: string | null; published_at: string | null; excerpt: string; processing: ContentProcessing | null;
}
export interface ArticleBookmarkPage { items: ArticleBookmark[]; total: number; next_offset: number | null }
const uuid = (id: unknown) => typeof id === 'string' && /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i.test(id);
function valid(item: ArticleBookmark) {
  return item && uuid(item.id) && typeof item.available === 'boolean' && Number.isFinite(Date.parse(item.saved_at))
    && (item.title === null || typeof item.title === 'string') && typeof item.platform === 'string'
    && (item.source_name === null || typeof item.source_name === 'string') && (item.source_url === null || safeSourceUrl(item.source_url))
    && (item.published_at === null || Number.isFinite(Date.parse(item.published_at))) && typeof item.excerpt === 'string'
    && (item.processing === null || validProcessing(item.processing));
}
export const articleBookmarkDriver = {
  async membership(ids: string[]) {
    const saved: string[] = [];
    for (let index = 0; index < ids.length; index += 100) {
      const batch = ids.slice(index, index + 100);
      const result = await personalRequest<{ saved_ids: string[] }>('/favorites/articles/status', 'POST', { ids: batch });
      if (!result || !Array.isArray(result.saved_ids) || !result.saved_ids.every(id => batch.includes(id))) throw new Error('文章收藏状态格式无效。');
      saved.push(...result.saved_ids);
    }
    return saved;
  },
  async page(offset: number) {
    const result = await personalRequest<ArticleBookmarkPage>(`/favorites/articles?limit=20&offset=${offset}`);
    if (!result || !Array.isArray(result.items) || !result.items.every(valid) || !Number.isInteger(result.total) || result.total < 0
      || (result.next_offset !== null && (!Number.isInteger(result.next_offset) || result.next_offset <= offset))) throw new Error('文章收藏列表格式无效。');
    return result;
  },
  async save(id: string) {
    if (!uuid(id)) throw new Error('文章标识无效。');
    const result = await personalRequest<ArticleBookmark>(`/favorites/articles/${id}`, 'PUT');
    if (!valid(result) || result.id !== id) throw new Error('文章收藏回执格式无效，请重载确认结果。');
    return result;
  },
  async remove(id: string) { if (!uuid(id)) throw new Error('文章标识无效。'); await personalRequest(`/favorites/articles/${id}`, 'DELETE'); },
};
