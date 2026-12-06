// Run in a dedicated, mounted Vite onboarding tab; all credentials are fictitious.
import { nextTick } from 'vue';
import { androidState } from '../src/platform/android-config.ts';
import { previewState } from '../src/platform/runtime-config.ts';

export async function verifyPasswordReset() {
  const original = window.fetch, preview = { ...previewState }, android = androidState.config;
  const assert = (value, message) => { if (!value) throw new Error(message); };
  const wait = async condition => {
    const end = performance.now() + 5000;
    while (!condition()) { if (performance.now() > end) throw new Error('Reset regression timeout'); await new Promise(r => requestAnimationFrame(r)); }
  };
  let codeStatus = 503, resetStatus = 400, requests = 0, gate = null, release;
  const field = id => document.getElementById(id);
  const fill = (id, value) => { field(id).value = value; field(id).dispatchEvent(new Event('input', { bubbles: true })); };
  const button = text => [...document.querySelectorAll('button')].find(b => b.textContent.trim() === text);
  try {
    previewState.enabled = false; androidState.config = null;
    window.fetch = async (url, init) => {
      const path = new URL(String(url), location.href).pathname;
      if (path.endsWith('/auth/password-reset/codes')) return Response.json({}, { status: codeStatus });
      if (path.endsWith('/auth/password-reset')) {
        requests++; await gate;
        return resetStatus === 204 ? new Response(null, { status: 204 }) : Response.json({}, { status: resetStatus });
      }
      return original(url, init);
    };
    button('忘记密码？').click(); await wait(() => field('account-code'));
    fill('account-email', 'reset-test@pku.edu.cn');
    await nextTick();
    button('获取验证码').click(); await wait(() => document.querySelector('[role="alert"]'));
    assert(document.querySelector('[role="alert"]').textContent.includes('暂不可用'), 'Mail failure was not shown');
    codeStatus = 202; button('获取验证码').click(); await wait(() => button('60s 后重发'));
    assert(button('60s 后重发').disabled, 'Code cooldown missing');
    fill('account-code', '123456'); fill('account-password', 'test-new-password'); fill('account-confirm', 'different-password');
    field('account-code').closest('form').requestSubmit(); await nextTick();
    assert(requests === 0 && document.querySelector('[role="alert"]').textContent.includes('不一致'), 'Confirmation was not checked');
    fill('account-confirm', 'test-new-password'); field('account-code').closest('form').requestSubmit();
    await wait(() => document.querySelector('[role="alert"]')?.textContent.includes('验证码错误'));
    resetStatus = 204; gate = new Promise(resolve => { release = resolve; });
    field('account-code').closest('form').requestSubmit(); field('account-code').closest('form').requestSubmit();
    await wait(() => requests === 2); await nextTick();
    assert(button('返回登录').disabled && field('account-email').disabled && field('account-password').disabled, 'Pending reset permits flow changes');
    release(); await wait(() => !field('account-code'));
    assert(field('account-password').value === '' && document.querySelector('[role="status"]').textContent.includes('已重置'), 'Success did not clear password and return to login');
    button('忘记密码？').click(); await wait(() => field('account-code'));
    assert(field('account-code').value === '' && field('account-confirm').value === '', 'Reopened reset retained secrets');
    button('返回登录').click(); await nextTick();
    return ['mail failure/retry, cooldown, confirmation, invalid code, duplicate submit, pending controls, success/return cleanup'];
  } finally {
    release?.(); window.fetch = original; Object.assign(previewState, preview); androidState.config = android;
  }
}
