export const interestLabels: Record<string, string> = { sport: '体育运动', film: '电影放映', club: '社团活动', lecture: '学术讲座', music: '音乐演出', volunteer: '课程旁听' };
export interface ContentProcessing {
  state: 'unprocessed' | 'pending' | 'processing' | 'ready' | 'unmatched' | 'failed' | 'ambiguous' | 'stale';
  content_hash: string; version: string; job_id: string | null; processed_at: string | null;
  summary_quote: string | null; tags: { tag: string; label: string; quote: string }[]; error: string | null;
}
export const processingLabels: Record<ContentProcessing['state'], string> = {
  unprocessed: '尚未分类', pending: '等待分类', processing: '正在分类', ready: '已分类', unmatched: '暂无匹配兴趣',
  failed: '分类暂不可用', ambiguous: '分类依据不足', stale: '原文已更新，等待重新分类',
};
export function validProcessing(value: unknown): value is ContentProcessing {
  const p = value as ContentProcessing;
  return !!p && Object.hasOwn(processingLabels, p.state) && typeof p.content_hash === 'string' && /^[a-f0-9]{64}$/.test(p.content_hash)
    && typeof p.version === 'string' && (p.job_id === null || typeof p.job_id === 'string')
    && (p.processed_at === null || Number.isFinite(Date.parse(p.processed_at)))
    && (p.summary_quote === null || typeof p.summary_quote === 'string') && (p.error === null || typeof p.error === 'string')
    && Array.isArray(p.tags) && p.tags.every(t => t && Object.hasOwn(interestLabels, t.tag) && t.label === interestLabels[t.tag] && typeof t.quote === 'string')
    && new Set(p.tags.map(t => t.tag)).size === p.tags.length;
}
