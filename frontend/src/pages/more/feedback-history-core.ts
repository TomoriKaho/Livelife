import type { FeedbackDetail, FeedbackPage } from '../../api/feedback-history.ts';

interface Driver { page(offset: number): Promise<FeedbackPage>; detail(id: string): Promise<FeedbackDetail> }
export function createFeedbackHistory(driver: Driver, identity: () => string | null) {
  let epoch = 0, lists = 0, details = 0;
  const message = (e: unknown) => e instanceof Error ? e.message : '反馈读取失败，请重试。';
  const api = {
    state: { items: [] as FeedbackDetail[], next: null as number | null, loading: false, loaded: false, error: '',
      detail: null as FeedbackDetail | null, detailLoading: false, detailError: '', selected: '' },
    clear() {
      epoch++; lists++; details++;
      Object.assign(api.state, { items: [], next: null, loading: false, loaded: false, error: '', detail: null, detailLoading: false, detailError: '', selected: '' });
    },
    async load(more = false) {
      if (more && (api.state.loading || api.state.next === null)) return;
      const current = epoch, request = ++lists, owner = identity();
      const valid = () => current === epoch && request === lists && owner === identity();
      if (!more) { api.state.items = []; api.state.next = null; api.state.loaded = false; }
      api.state.loading = true; api.state.error = '';
      try {
        if (!owner) throw new Error('请登录后查看自己的反馈。');
        const page = await driver.page(more ? api.state.next! : 0);
        if (!valid()) return;
        api.state.items = [...new Map([...api.state.items, ...page.items].map(item => [item.id, item])).values()];
        api.state.next = page.next_offset; api.state.loaded = true;
      } catch (e) { if (valid()) api.state.error = message(e); }
      finally { if (valid()) api.state.loading = false; }
    },
    async select(id: string) {
      const current = epoch, request = ++details, owner = identity();
      const valid = () => current === epoch && request === details && owner === identity();
      api.state.selected = id; api.state.detail = null; api.state.detailError = ''; api.state.detailLoading = !!id;
      if (!id) return;
      try {
        if (!owner) throw new Error('请登录后查看自己的反馈。');
        const result = await driver.detail(id);
        if (valid()) api.state.detail = result;
      } catch (e) { if (valid()) api.state.detailError = message(e); }
      finally { if (valid()) api.state.detailLoading = false; }
    },
  };
  return api;
}
