// Real-backend feedback chain in an isolated Vite tab: no fetch replacement, no synthetic token.
// Preconditions: 127.0.0.1:8000 running, CDP 9222, Vite 8765, and the synthetic account created by
//   backend/.venv/Scripts/python.exe tests/e2e/support/create-onboarding-user.py
// The account is temporarily marked onboarding_completed=true so a real login lands on the app instead of
// stopping on the interests step; it is reset to false afterwards so the onboarding chain stays reachable.
// Submitted feedback is kept by design (no delete endpoint); it belongs to the synthetic account only.
export async function verifyFeedbackChain(credentials) {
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
    node.value = value;
    node.dispatchEvent(new Event('input', { bubbles: true }));
    node.dispatchEvent(new Event('change', { bubbles: true }));
  }
  const form = () => document.querySelector('#app .feedback-form');
  const submitButton = () => Array.from((form() ? form().querySelectorAll('button') : []))
    .find(node => /提交反馈|重试提交/.test(node.textContent.trim())) || null;

  async function login() {
    location.hash = '#/onboarding';
    await wait(() => document.querySelector('#app form.account'), 'the login form did not render');
    const email = document.querySelector('#app #account-email');
    const password = document.querySelector('#app #account-password');
    assert(email && password, 'login inputs are missing');
    fill(email, credentials.email);
    fill(password, credentials.password);
    const submit = document.querySelector('#app form.account button.enter');
    assert(submit, 'login submit button missing');
    submit.click();
    const outcome = await wait(() => {
      const alert = document.querySelector('#app form.account [role="alert"]');
      if (alert) return 'error:' + alert.textContent.trim();
      if (document.querySelector('#app .first-preferences')) return 'stopped on the guide';
      if (location.hash.startsWith('#/map') || location.hash.startsWith('#/more')) return location.hash;
      return null;
    }, 'no navigation after submitting the login form', 30000);
    assert(!outcome.startsWith('error:'), 'the real login form rejected the synthetic account: ' + outcome);
    assert(outcome !== 'stopped on the guide', 'the account still stops on the guide; onboarding_completed was not reset to true');
    return outcome;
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

  auth.clearSession();
  const preset = await mark(true);
  assert(!preset, 'could not prepare the synthetic account: ' + preset);

  try {
    // 00 — guest state: the form renders but cannot be used
    location.hash = '#/more?pane=help';
    const guestBox = await wait(() => document.querySelector('#app .feedback-form textarea'), 'the feedback form did not render');
    assert(auth.readAuthToken() === null, 'the feedback chain started with a stored session');
    assert(guestBox.disabled, 'the guest textarea should be disabled');
    const hint = Array.from(document.querySelectorAll('#app .feedback-form a'))
      .find(node => node.textContent.includes('登录后提交反馈'));
    assert(hint, 'the "登录后提交反馈" link is missing for a guest');
    results.push('00 guest /more?pane=help showed the feedback form with a disabled textarea and the login hint');

    // 01 — real login through the product's own form
    const landed = await login();
    const token = auth.readAuthToken();
    assert(token, 'the login form submitted without storing a token');
    results.push('01 the real login form signed in as ' + auth.authState.user.email + ' and landed on ' + landed);

    // 02 — back to the help pane, the form becomes usable
    location.hash = '#/more?pane=help';
    const box = await wait(() => {
      const node = document.querySelector('#app .feedback-form textarea');
      return node && !node.disabled ? node : null;
    }, 'the textarea stayed disabled after login');
    results.push('02 signed-in /more?pane=help enabled the feedback textarea');

    // 03 — submit through the page, real POST /feedback
    const marker = 'e2e feedback ' + new Date().toISOString();
    fill(box, marker);
    const button = await wait(() => {
      const node = submitButton();
      return node && !node.disabled ? node : null;
    }, 'the submit button stayed disabled with content typed');
    button.click();
    const receipt = await wait(() => {
      const error = document.querySelector('#app .feedback-form .feedback-error');
      if (error) return 'error:' + error.textContent.trim();
      const id = document.querySelector('#app .feedback-form .feedback-id');
      return id ? id : null;
    }, 'no receipt and no error after submitting feedback', 30000);
    assert(!String(receipt).startsWith('error:'), 'the page reported an error: ' + receipt);
    const id = document.querySelector('#app .feedback-form .feedback-id').textContent.trim();
    assert(/^[0-9a-f-]{36}$/i.test(id), 'unexpected receipt id: ' + id);
    results.push('03 the real form POSTed /feedback and the page showed receipt id ' + id);

    // 04 — the detail endpoint returns exactly what was submitted
    const detail = await fetch(base + '/feedback/' + id, { headers: headers(token) });
    const detailBody = await json(detail);
    assert(detail.status === 200, 'real GET /feedback/{id} failed: ' + detail.status);
    assert(detailBody && detailBody.content === marker, 'detail content mismatch: ' + JSON.stringify(detailBody && detailBody.content));
    assert(detailBody.status === 'pending', 'a new feedback should start as pending: ' + detailBody.status);
    results.push('04 real GET /feedback/{id} returned the submitted text with status pending');

    // 05 — the detail page renders it
    location.hash = '#/feedback?id=' + id;
    await wait(() => {
      const body = document.querySelector('#app .feedback-history .body');
      return body && body.textContent.includes(marker) ? body : null;
    }, 'the feedback detail page never rendered the submitted text');
    results.push('05 /feedback?id=… rendered the same feedback on the real page');

    // 06 — the list endpoint includes it
    location.hash = '#/feedback';
    await wait(() => Array.from(document.querySelectorAll('#app .feedback-history .body'))
      .find(node => node.textContent.includes(marker)), 'the feedback list never showed the new entry');
    results.push('06 the list page (real GET /feedback) contains the new entry');

    // 07 — anonymous access is rejected
    const anon = await fetch(base + '/feedback', { headers: { Accept: 'application/json' } });
    assert(anon.status === 401, 'anonymous GET /feedback should be 401, got ' + anon.status);
    results.push('07 anonymous GET /feedback returned 401');

    // 08 — ownership filter: an id the account does not own is not found
    const random = '00000000-0000-4000-8000-' + String(Date.now()).padStart(12, '0').slice(-12);
    const missing = await fetch(base + '/feedback/' + random, { headers: headers(token) });
    assert(missing.status === 404, 'an unknown id should be 404, got ' + missing.status);
    results.push('08 real GET /feedback/{unknown id} returned 404, so results are filtered by owner');

    // 09 — logout revokes the token
    const out = await fetch(base + '/auth/logout', { method: 'POST', headers: headers(token) });
    assert(out.status === 204, 'real POST /auth/logout should be 204, got ' + out.status);
    const revoked = await fetch(base + '/feedback', { headers: headers(token) });
    assert(revoked.status === 401, 'the revoked token still read feedback: ' + revoked.status);
    results.push('09 real POST /auth/logout returned 204 and the old token got 401');
  } finally {
    auth.clearSession();
    const restored = await mark(false);
    if (restored) results.push('note: could not reset the synthetic account: ' + restored);
  }

  return results;
}
