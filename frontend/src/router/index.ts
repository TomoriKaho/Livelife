import { readAuthToken, restoreSession } from '../api/auth';
import { defineAsyncComponent, h } from 'vue';
import type { Component, DefineComponent } from 'vue';
import type { RouteRecordRaw } from 'vue-router';
import { createRouter, createWebHashHistory } from 'vue-router';
import type { PageMeta } from '../types';
import PageLoadNotice from '../components/PageLoadNotice.vue';

type PageModule = {
  default: DefineComponent<object, object, unknown>;
};

// 每个页面自己维护元数据；路由只急切读取 pageMeta（?page-meta 虚拟模块），
// 页面组件按需加载，首次进入某页时才请求对应分包（#144）。
const metas = import.meta.glob<PageMeta>('../pages/*Page.vue', { eager: true, query: '?page-meta', import: 'pageMeta' });
const loaders = import.meta.glob<PageModule>('../pages/*Page.vue');

const PageLoading = { name: 'PageLoading', render: () => h(PageLoadNotice, { state: 'loading' }) };
const PageLoadError = { name: 'PageLoadError', render: () => h(PageLoadNotice, { state: 'error' }) };
// 分包超过延迟才显示“加载中”，超时或失败显示“重新加载”。
// 同一文档内浏览器会缓存失败的模块请求，重新 import 不会重新发请求；
// 失败后的重试由提示里的整页重新加载完成。
const PAGE_LOAD_DELAY = 150;
const PAGE_LOAD_TIMEOUT = 20000;

function loadPage(file: string) {
  const load = loaders[file];
  if (!load) throw new Error(`${file} 缺少页面组件`);
  return async () => (await load()).default;
}

const pages = Object.keys(loaders)
  .map((file) => {
    const meta = metas[file];
    if (!meta?.key || !meta?.id) {
      throw new Error(`${file} 必须导出包含 key、id 的 pageMeta`);
    }
    const component = defineAsyncComponent({
      loader: loadPage(file),
      loadingComponent: PageLoading,
      errorComponent: PageLoadError,
      delay: PAGE_LOAD_DELAY,
      timeout: PAGE_LOAD_TIMEOUT,
    });
    return { ...meta, component };
  })
  .sort((a, b) => a.id.localeCompare(b.id));

const keys = pages.map((page) => page.key);
if (new Set(keys).size !== keys.length) throw new Error('页面的 pageMeta.key 不可重复');

const routes: RouteRecordRaw[] = [
  { path: '/', redirect: '/map' },
  { path: '/login', redirect: '/onboarding' },
  ...pages.map(({ component, ...meta }) => ({
    path: `/${meta.key}` as const,
    name: meta.key,
    component: component as Component,
    meta,
  })),
  { path: '/:pathMatch(.*)*', redirect: '/map' },
];

const router = createRouter({
  history: createWebHashHistory(),
  routes,
});
// The server remains the authorization boundary; this avoids a dead composer.
router.beforeEach(async to => {
  if (to.name !== 'agent') return;
  if (await restoreSession()) return;
  // A stored token that could not be checked is not a logout.
  if (readAuthToken()) return;
  return { name: 'onboarding' };
});
export default router;
