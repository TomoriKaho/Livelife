import { readonly, ref } from 'vue';

export type Appearance = 'default' | 'pixel';
export const appearanceNames = { default: '彩铅手绘', pixel: '燕园像素' } as const;
const preferenceKey = 'livelife.appearance.v1';
const active = ref<Appearance>('default');
export const appearance = readonly(active);
export const appearanceNotice = ref('');
let generation = 0;

export async function setAppearance(next: Appearance, restore = false) {
  const request = ++generation;
  appearanceNotice.value = '';
  if (next === 'pixel') {
    try { await import('./pixel/system.css'); }
    catch {
      if (request !== generation) return;
      next = 'default';
      appearanceNotice.value = '像素资源未能加载，已使用彩铅手绘。可稍后再试。';
    }
  }
  if (request !== generation) return;
  const changed = active.value !== next;
  document.documentElement.dataset.sketchTheme = next;
  active.value = next;
  if (!restore) {
    try { localStorage.setItem(preferenceKey, next); }
    catch { appearanceNotice.value ||= '当前风格仅本次生效，设备未允许保存。'; }
    if (changed && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      document.querySelector('.phone-shell')?.animate?.([{ opacity: .78 }, { opacity: 1 }], { duration: 170 });
    }
  }
}

export function restoreAppearance() {
  let next: Appearance = 'default';
  try { if (localStorage.getItem(preferenceKey) === 'pixel') next = 'pixel'; }
  catch { next = 'default'; }
  return setAppearance(next, true);
}
