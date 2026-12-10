import { appearance, setAppearance } from '../src/themes/appearance.ts';

export async function verifyAppearance() {
  const shell = document.querySelector('.phone-shell');
  if (!shell) throw new Error('请先打开正式应用页面');
  const original = appearance.value;
  const editor = document.querySelector('textarea');
  const draft = editor?.value;
  const route = location.hash;
  const assert = (condition, message) => { if (!condition) throw new Error(message); };
  try {
    const first = setAppearance('pixel', true);
    const second = setAppearance('default', true);
    await Promise.all([first, second]);
    assert(appearance.value === 'default', '迟到的资源覆盖了最后选择');
    await setAppearance('pixel', true);
    assert(appearance.value === 'pixel' && document.documentElement.dataset.sketchTheme === 'pixel', '根主题未更新');
    const layer = document.querySelector('.sketch-decoration:not(.fill-only)');
    assert(layer && getComputedStyle(layer, '::after').borderImageSlice === '8', '像素九宫格未生效');
    await setAppearance('default', true);
    assert(document.querySelector('.phone-shell') === shell && route === location.hash, '切换重建了应用或改变路由');
    assert(!editor || (document.contains(editor) && editor.value === draft), '切换重建了输入框或清空草稿');
    return '主题竞态、装饰契约、外壳、路由与当前输入框检查通过';
  } finally {
    await setAppearance(original, true);
  }
}
