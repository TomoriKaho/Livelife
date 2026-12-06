import type { ArticleBookmark, ArticleBookmarkPage } from '../api/article-bookmarks.ts';

interface Driver { membership(ids: string[]): Promise<string[]>; page(offset: number): Promise<ArticleBookmarkPage>; save(id: string): Promise<ArticleBookmark>; remove(id: string): Promise<void> }
export function createArticleBookmarks(driver: Driver, token: () => string | null) {
  const state = { saved: {} as Record<string, boolean>, busy: {} as Record<string, boolean>, errors: {} as Record<string, string>,
    items: [] as ArticleBookmark[], total: 0, next: null as number | null, loading: false, loaded: false, error: '' };
  let generation = 0, listGeneration = 0, membershipGeneration = 0;
  const writes = new Map<string, number>();
  const reads = new Map<string, number>();
  const message = (e: unknown) => e instanceof Error ? e.message : '文章收藏未完成，请重试或刷新确认。';
  // A wrapper can install reactive state without closing over a nonreactive copy.
  const api = {
    state,
    clear() { generation++; listGeneration++; membershipGeneration++; writes.clear(); reads.clear(); Object.assign(api.state, { saved: {}, busy: {}, errors: {}, items: [], total: 0, next: null, loading: false, loaded: false, error: '' }); },
    async membership(ids: string[]) {
      if (!token()) return;
      const current = generation, request = ++membershipGeneration, identity = token();
      const versions = new Map(ids.map(id => [id, writes.get(id) || 0]));
      for (const id of ids) reads.set(id, request);
      try {
        const result = await driver.membership(ids);
        if (current !== generation || identity !== token()) return;
        for (const id of ids) if (reads.get(id) === request && versions.get(id) === (writes.get(id) || 0)) { api.state.saved[id] = result.includes(id); delete api.state.errors[id]; }
      } catch (error) { if (current === generation && identity === token()) for (const id of ids) if (reads.get(id) === request && versions.get(id) === (writes.get(id) || 0)) api.state.errors[id] = message(error); }
    },
    async load(more = false) {
      if (more && (api.state.loading || api.state.next === null)) return;
      const current = generation, request = ++listGeneration, identity = token();
      if (!more) { api.state.items = []; api.state.next = null; }
      api.state.loading = true; api.state.error = '';
      try {
        if (!identity) throw new Error('请登录后查看自己的文章收藏。');
        const result = await driver.page(more ? api.state.next! : 0);
        if (current !== generation || request !== listGeneration || identity !== token()) return;
        api.state.items = [...new Map([...api.state.items, ...result.items].map(item => [item.id, item])).values()];
        for (const item of result.items) api.state.saved[item.id] = true;
        api.state.total = result.total; api.state.next = result.next_offset; api.state.loaded = true;
      } catch (error) { if (current === generation && request === listGeneration && identity === token()) api.state.error = message(error); }
      finally { if (current === generation && request === listGeneration) api.state.loading = false; }
    },
    async toggle(id: string) {
      if (!token() || api.state.busy[id] || api.state.saved[id] === undefined) return;
      const current = generation, identity = token(), saved = api.state.saved[id];
      writes.set(id, (writes.get(id) || 0) + 1); listGeneration++; api.state.loading = false;
      api.state.busy[id] = true; delete api.state.errors[id];
      try {
        if (saved) await driver.remove(id); else await driver.save(id);
        if (current !== generation || identity !== token()) return;
        listGeneration++; api.state.loading = false; writes.set(id, (writes.get(id) || 0) + 1);
        api.state.saved[id] = !saved;
        if (saved) {
          const wasListed = api.state.items.some(item => item.id === id);
          api.state.items = api.state.items.filter(item => item.id !== id); api.state.total = Math.max(0, api.state.total - 1);
          if (wasListed && api.state.next !== null) api.state.next = Math.max(0, api.state.next - 1);
        }
        api.state.loaded = false;
      } catch (error) { if (current === generation && identity === token()) api.state.errors[id] = message(error); }
      finally { if (current === generation && identity === token()) api.state.busy[id] = false; }
    },
  };
  return api;
}
