import type { Plugin } from 'vite';

/** 从 Page.vue 的 <script> 块提取 `export const pageMeta = {...}` 对象字面量源码。 */
export function extractPageMeta(source: string, file?: string): string;
/** Vite 插件：`xxxPage.vue?page-meta` 虚拟模块只导出 pageMeta，不导入页面组件。 */
export function pageMetaPlugin(): Plugin;
