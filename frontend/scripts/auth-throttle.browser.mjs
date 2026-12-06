// Run in an isolated Vite tab; synthetic inputs and a local response stub only.
import router from '../src/router/index.ts';
import { authState, writeAuthToken } from '../src/api/auth.ts';
import { previewState } from '../src/platform/runtime-config.ts';
import { androidState } from '../src/platform/android-config.ts';
const assert = (value, text) => { if (!value) throw new Error(text); };
const waitFor = async condition => {
  const until = performance.now() + 5000;
  while (!condition()) {
    if (performance.now() > until) throw new Error('Authentication UI regression timed out');
    await new Promise(resolve => requestAnimationFrame(resolve));
  }
};
export async function verifyLoginCooldown() {
  const key = 'livelife.auth.token', local = localStorage.getItem(key), session = sessionStorage.getItem(key), user = authState.user;
  const route = router.currentRoute.value.fullPath, originalFetch = window.fetch, preview = { ...previewState }, android = androidState.config;
  let calls = 0;
  try {
    writeAuthToken(null); previewState.enabled = false; androidState.config = null;
    window.fetch = async (url, init) => {
      if (String(url).endsWith('/auth/login')) { calls++; return new Response(null, { status: 429, headers: { 'Retry-After': '2' } }); }
      return originalFetch(url, init);
    };
    await router.push('/onboarding');
    await waitFor(() => document.querySelector('#account-email'));
    const form = document.querySelector('#app form.account');
    const fill = (selector, value) => { const field = form.querySelector(selector); field.value = value; field.dispatchEvent(new Event('input', { bubbles: true })); };
    fill('#account-email', 'synthetic@pku.edu.cn'); fill('input[type=password]', 'synthetic-only');
    form.requestSubmit();
    await waitFor(() => form.textContent.includes('倒计时'));
    const submit = () => form.querySelector('button[type=submit]');
    assert(submit().disabled, 'Cooldown did not disable login');
    form.requestSubmit(); await new Promise(resolve => requestAnimationFrame(resolve));
    assert(calls === 1, 'Duplicate submit bypassed the UI cooldown');
    [...form.querySelectorAll('button')].find(b => b.textContent === '忘记密码？').click();
    await waitFor(() => submit().textContent.includes('重置密码'));
    assert(!submit().disabled, 'Login cooldown blocked recovery');
    [...form.querySelectorAll('button')].find(b => b.textContent === '返回登录').click();
    await waitFor(() => submit().textContent.includes('登录并进入'));
    assert(submit().disabled, 'Switching modes cleared the cooldown');
    await waitFor(() => !submit().disabled);
    assert(calls === 1, 'Cooldown issued an automatic login request');
    return '429 countdown, duplicate suppression, recovery access, mode switching and timed recovery passed (mock API)';
  } finally {
    await router.push('/calendar'); window.fetch = originalFetch;
    writeAuthToken(local || session, !!local); authState.user = user;
    Object.assign(previewState, preview); androidState.config = android;
    await router.push(route);
  }
}
