// Real-backend password-reset chain: no fetch replacement, no synthetic token.
// Preconditions: 127.0.0.1:8000 running with SMTP pointed at the local catcher
// (tests/e2e/support/smtp-catcher.py: SMTP 2525 + HTTP 2526), CDP 9222, Vite 8765.
// The code travels through a real SMTP conversation (STARTTLS) to the local catcher;
// the account's password is reset to a temp value, then restored to the credentials value.
export async function verifyPasswordResetChain(credentials) {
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
  const requests = () => performance.getEntriesByType('resource').map(entry => entry.name);
  function fill(node, value) {
    node.focus();
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    setter.call(node, value);
    node.dispatchEvent(new Event('input', { bubbles: true }));
    node.dispatchEvent(new Event('change', { bubbles: true }));
  }
  const form = () => document.querySelector('#app form.account');
  const field = sel => document.querySelector('#app ' + sel);
  const buttonText = text => Array.from(document.querySelectorAll('#app form.account button'))
    .find(node => node.textContent.trim() === text) || null;

  async function loginApi(email, password) {
    const response = await fetch(base + '/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password, remember: false }),
    });
    return { status: response.status, body: await json(response) };
  }

  auth.clearSession();
  const tempPassword = 'Rst-' + Math.random().toString(36).slice(2, 10) + '-pw';
  let resetDone = false;
  try {
    // 00 — open the onboarding login form, switch to the reset mode
    location.hash = '#/onboarding';
    await wait(() => form(), 'the login form did not render');
    const forgot = buttonText('忘记密码？');
    assert(forgot, 'the 忘记密码？ entry is missing');
    forgot.click();
    await wait(() => field('#account-code'), 'the reset form did not open');
    results.push('00 忘记密码？ switched the real onboarding form to reset mode');

    // 01 — request a code for the real synthetic account
    fill(field('#account-email'), credentials.email);
    const codeButton = await wait(() => {
      const node = Array.from(form().querySelectorAll('button')).find(b => /获取验证码/.test(b.textContent.trim()));
      return node && !node.disabled ? node : null;
    }, 'the 获取验证码 button stayed disabled');
    codeButton.click();
    await wait(() => (form().querySelector('[role="status"]')?.textContent || '').includes('重置验证码已发送'),
      'the reset-code notice did not appear', 30000);
    assert(requests().some(url => url.includes('/auth/password-reset/codes')), 'no real POST /auth/password-reset/codes observed');
    results.push('01 获取验证码 hit real POST /auth/password-reset/codes and showed the generic notice');

    // 02 — read the 6-digit code from the local SMTP catcher (the backend really spoke SMTP + STARTTLS)
    const mail = await (await fetch('http://127.0.0.1:2526/latest?ts=' + Date.now())).json();
    assert(mail && mail.to === credentials.email, 'the catcher has no mail for the account: ' + JSON.stringify(mail).slice(0, 120));
    assert(/^\d{6}$/.test(mail.code || ''), 'no 6-digit code in the captured mail');
    results.push('02 the SMTP catcher received the reset mail for ' + mail.to + ' (code ' + mail.code[0] + '*** hidden)');

    // 03 — a wrong code is rejected with an error and stays on the reset form
    fill(field('#account-code'), mail.code === '000000' ? '111111' : '000000');
    fill(field('#account-password'), tempPassword);
    fill(field('#account-confirm'), tempPassword);
    const submit = buttonText('重置密码');
    assert(submit, 'the 重置密码 submit button is missing');
    await wait(() => submit && !submit.disabled, 'the reset submit stayed disabled');
    submit.click();
    const errText = await wait(() => {
      const node = form().querySelector('.form-message.error');
      return node && node.textContent.trim() ? node.textContent.trim() : null;
    }, 'a wrong code was not rejected', 30000);
    results.push('03 a wrong code was rejected: ' + errText.slice(0, 48));

    // 04 — the real code resets the password and returns to login mode
    fill(field('#account-code'), mail.code);
    const submit2 = await wait(() => {
      const node = buttonText('重置密码');
      return node && !node.disabled ? node : null;
    }, 'the submit button is not clickable after the rejection');
    submit2.click();
    await wait(() => (form().querySelector('[role="status"]')?.textContent || '').includes('密码已重置'),
      'the page did not confirm 密码已重置', 30000);
    resetDone = true;
    results.push('04 the real code reset the password and the page confirmed 密码已重置');

    // 05 — old password no longer logs in, new one does
    const oldTry = await loginApi(credentials.email, credentials.password);
    assert(oldTry.status === 401, 'the old password still logged in: ' + oldTry.status);
    results.push('05 real POST /auth/login with the old password returned 401');

    const newTry = await loginApi(credentials.email, tempPassword);
    assert(newTry.status === 200 && newTry.body && newTry.body.access_token, 'the new password did not log in: ' + newTry.status);
    results.push('06 real POST /auth/login with the reset password returned 200');

    // 06 — restore the original password through the real change-password API
    const restore = await fetch(base + '/auth/password', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...headers(newTry.body.access_token) },
      body: JSON.stringify({ current_password: tempPassword, new_password: credentials.password }),
    });
    assert(restore.status === 204, 'restoring the original password failed: ' + restore.status);
    resetDone = false;
    await fetch(base + '/auth/logout', { method: 'POST', headers: headers(newTry.body.access_token) });
    const backTry = await loginApi(credentials.email, credentials.password);
    assert(backTry.status === 200, 'the original password did not log in after restore: ' + backTry.status);
    if (backTry.body && backTry.body.access_token) {
      await fetch(base + '/auth/logout', { method: 'POST', headers: headers(backTry.body.access_token) });
    }
    results.push('07 real POST /auth/password restored the original password (original logs in again, 200)');
    return results;
  } finally {
    auth.clearSession();
    if (resetDone) {
      try {
        const back = await loginApi(credentials.email, tempPassword);
        if (back.status === 200 && back.body && back.body.access_token) {
          await fetch(base + '/auth/password', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', ...headers(back.body.access_token) },
            body: JSON.stringify({ current_password: tempPassword, new_password: credentials.password }),
          });
          await fetch(base + '/auth/logout', { method: 'POST', headers: headers(back.body.access_token) });
          results.push('note: restored the original password in finally');
        }
      } catch { /* best-effort */ }
    }
  }
}
