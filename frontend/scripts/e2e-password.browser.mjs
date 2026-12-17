// Real-backend change-password chain: no fetch replacement, no synthetic token.
// Preconditions: 127.0.0.1:8000 running, CDP 9222, Vite 8765, and the local synthetic account from
//   backend/.venv/Scripts/python.exe tests/e2e/support/create-onboarding-user.py
// The password is changed to a temporary value, verified through real login, then changed BACK to the
// original value (credentials file stays valid). onboarding_completed is temporarily true and reset.
export async function verifyPasswordChain(credentials) {
  const auth = await import('/src/api/auth.ts');
  const { getApiBaseUrl } = await import('/src/platform/web.ts');
  const base = getApiBaseUrl().replace(/\/+$/, '');
  const results = [];
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const assert = (condition, message) => { if (!condition) throw new Error(message); };
  async function wait(check, label, timeout = 25000) {
    const until = Date.now() + timeout;
    while (Date.now() < until) { const value = check(); if (value) return value; await sleep(50); }
    throw new Error(label);
  }
  const json = response => response.json().catch(() => null);
  const headers = token => ({ Authorization: 'Bearer ' + token, Accept: 'application/json' });
  function fill(node, value) {
    node.focus();
    // Use the native setter so Vue's v-model (which tracks the last assigned value) sees the change.
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    setter.call(node, value);
    node.dispatchEvent(new Event('input', { bubbles: true }));
    node.dispatchEvent(new Event('change', { bubbles: true }));
  }

  async function mark(onboarded) {
    const login = await fetch(base + '/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email: credentials.email, password: credentials.password, remember: false }),
    });
    if (login.status !== 200) return 'preflight login ' + login.status;
    const body = await json(login);
    const token = body && body.access_token;
    if (!token) return 'preflight login returned no token';
    const patch = await fetch(base + '/preferences/me', {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json', ...headers(token) },
      body: JSON.stringify({ onboarding_completed: onboarded }),
    });
    await fetch(base + '/auth/logout', { method: 'POST', headers: headers(token) });
    return patch.status === 200 ? null : 'preferences patch ' + patch.status;
  }

  async function loginWith(email, password) {
    const response = await fetch(base + '/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password, remember: false }),
    });
    return { status: response.status, body: await json(response) };
  }

  auth.clearSession();
  const preset = await mark(true);
  assert(!preset, 'could not prepare the synthetic account: ' + preset);

  const tempPassword = 'E2e-' + Math.random().toString(36).slice(2, 10) + '-pw';
  let changed = false;
  try {
    // 00 — real login through the form
    location.hash = '#/onboarding';
    await wait(() => document.querySelector('#app form.account'), 'the login form did not render');
    fill(document.querySelector('#app #account-email'), credentials.email);
    fill(document.querySelector('#app #account-password'), credentials.password);
    document.querySelector('#app form.account button.enter').click();
    const landed = await wait(() => {
      const alert = document.querySelector('#app form.account [role="alert"]');
      if (alert) return 'error:' + alert.textContent.trim();
      if (document.querySelector('#app .first-preferences')) return 'stopped on the guide';
      if (location.hash.startsWith('#/map') || location.hash.startsWith('#/more')) return location.hash;
      return null;
    }, 'no navigation after submitting the login form', 30000);
    assert(!landed.startsWith('error:') && landed !== 'stopped on the guide', 'real login failed: ' + landed);
    const token = auth.readAuthToken();
    assert(token, 'the login form submitted without storing a token');
    results.push('00 the real login form signed in as ' + auth.authState.user.email);

    // 01 — open account pane and the change-password form
    location.hash = '#/more';
    const row = await wait(() => Array.from(document.querySelectorAll('#app .menu-row'))
      .find(node => node.textContent.includes('账户与隐私')), 'the account menu row did not render');
    row.click();
    const openBtn = await wait(() => Array.from(document.querySelectorAll('#app button'))
      .find(node => node.textContent.trim() === '修改密码'), 'the 修改密码 button did not render');
    openBtn.click();
    await wait(() => document.querySelector('#app input[aria-label="当前密码"]'), 'the change-password form did not open');
    results.push('01 /more → 账户与隐私 → 修改密码 opened the real form');

    const saveButton = () => Array.from(document.querySelectorAll('#app button'))
      .find(node => node.textContent.trim() === '保存新密码') || null;
    async function clickSave() {
      const button = await wait(() => {
        const node = saveButton();
        return node && !node.disabled ? node : null;
      }, 'the 保存新密码 button stayed disabled after filling the form');
      button.click();
    }

    // 02 — mismatch is rejected client-side before any request
    fill(document.querySelector('#app input[aria-label="当前密码"]'), credentials.password);
    fill(document.querySelector('#app input[aria-label="新密码"]'), tempPassword);
    fill(document.querySelector('#app input[aria-label="确认新密码"]'), tempPassword + 'x');
    await clickSave();
    await wait(() => (document.querySelector('#app form [role="alert"]')?.textContent || '').includes('不一致'),
      'a mismatched confirmation was not rejected');
    results.push('02 mismatched new/confirm passwords were rejected before any request');

    // 03 — submit the real change
    fill(document.querySelector('#app input[aria-label="确认新密码"]'), tempPassword);
    await clickSave();
    await wait(() => (document.querySelector('#app .more-notice')?.textContent || '').includes('密码已修改'),
      'the page did not confirm the password change', 30000);
    changed = true;
    results.push('03 the real form POSTed /auth/password and the page confirmed 密码已修改');

    // 04 — current device session stays valid
    const me = await fetch(base + '/auth/me', { headers: headers(token) });
    assert(me.status === 200, 'the current session should remain valid after changing password: ' + me.status);
    results.push('04 the current device session stayed valid (GET /auth/me 200)');

    // 05 — old password no longer logs in, new one does
    const oldTry = await loginWith(credentials.email, credentials.password);
    assert(oldTry.status === 401, 'the old password still logged in: ' + oldTry.status);
    results.push('05 real POST /auth/login with the OLD password returned 401');

    const newTry = await loginWith(credentials.email, tempPassword);
    assert(newTry.status === 200 && newTry.body && newTry.body.access_token, 'the new password did not log in: ' + newTry.status);
    const newToken = newTry.body.access_token;
    results.push('05b real POST /auth/login with the NEW password returned 200');

    // 06 — change back to the original password using the new session
    const restore = await fetch(base + '/auth/password', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...headers(newToken) },
      body: JSON.stringify({ current_password: tempPassword, new_password: credentials.password }),
    });
    assert(restore.status === 204, 'restoring the original password failed: ' + restore.status);
    changed = false;
    const backTry = await loginWith(credentials.email, credentials.password);
    assert(backTry.status === 200, 'the original password did not log in after restore: ' + backTry.status);
    if (backTry.body && backTry.body.access_token) {
      await fetch(base + '/auth/logout', { method: 'POST', headers: headers(backTry.body.access_token) });
    }
    results.push('06 real POST /auth/password restored the original password and it logs in again (200)');

    // 07 — logout through API revokes the session used for the restore; the old page token is
    // already invalid because changing the password revokes every other session.
    const out = await fetch(base + '/auth/logout', { method: 'POST', headers: headers(newToken) });
    assert(out.status === 204, 'real POST /auth/logout should be 204, got ' + out.status);
    auth.clearSession();
    const revoked = await fetch(base + '/auth/me', { headers: headers(newToken) });
    assert(revoked.status === 401, 'the revoked token still read /auth/me: ' + revoked.status);
    const oldSession = await fetch(base + '/auth/me', { headers: headers(token) });
    assert(oldSession.status === 401, 'the first page session survived the password change: ' + oldSession.status);
    results.push('07 real POST /auth/logout returned 204, the logged-out token got 401, and the first page session was revoked by the password change');
    return results;
  } finally {
    auth.clearSession();
    if (changed) {
      // Best-effort restore so the credentials file stays valid for other chains.
      try {
        const back = await loginWith(credentials.email, tempPassword);
        if (back.status === 200 && back.body && back.body.access_token) {
          await fetch(base + '/auth/password', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', ...headers(back.body.access_token) },
            body: JSON.stringify({ current_password: tempPassword, new_password: credentials.password }),
          });
          await fetch(base + '/auth/logout', { method: 'POST', headers: headers(back.body.access_token) });
          results.push('note: restored the original password in finally');
        }
      } catch { /* leave the note to the caller */ }
    }
    const restored = await mark(false);
    if (restored) results.push('note: could not reset the synthetic account: ' + restored);
  }
}
