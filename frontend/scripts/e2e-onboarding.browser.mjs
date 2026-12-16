// Real-backend onboarding branch in an isolated Vite tab: no fetch replacement, no synthetic token.
// Preconditions: 127.0.0.1:8000 running, CDP 9222, Vite 8765, and the local synthetic account created by
//   backend/.venv/Scripts/python.exe tests/e2e/support/create-onboarding-user.py
// The driver injects email/password read from tests/e2e/.out/onboarding-credentials.json (untracked);
// this script never guesses a password and never writes to the shared blank-login identity.
// The account starts with no preference row, so GET /preferences/me reports onboarding_completed=false and a
// real login must stop on the interests step instead of jumping to the returnTo target.
export async function verifyOnboardingBranch(credentials) {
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
  const firstPrefs = () => document.querySelector('#app .first-preferences');
  const settingsForm = () => document.querySelector('#app .first-preferences .personal-settings form');
  const skipButton = () => Array.from(document.querySelectorAll('#app .first-preferences button'))
    .find(node => node.textContent.trim() === '暂时跳过') || null;
  function fill(node, value) {
    node.focus();
    node.value = value;
    node.dispatchEvent(new Event('input', { bubbles: true }));
    node.dispatchEvent(new Event('change', { bubbles: true }));
  }
  const json = response => response.json().catch(() => null);
  const readPrefs = async token => {
    const response = await fetch(base + '/preferences/me', {
      headers: { Authorization: 'Bearer ' + token, Accept: 'application/json' },
    });
    return { status: response.status, body: await json(response) };
  };
  auth.clearSession();
  try {
    location.hash = '#/onboarding';
    await wait(() => document.querySelector('#app form.account'), 'the login form did not render');
    assert(auth.readAuthToken() === null, 'onboarding unexpectedly started with a stored session');
    const email = document.querySelector('#app #account-email');
    const password = document.querySelector('#app #account-password');
    assert(email && password, 'login inputs are missing');
    fill(email, credentials.email);
    fill(password, credentials.password);
    // No noValidate override here: the synthetic account has a real campus address and a real scrypt
    // password, so the product's own required/type/pattern checks have to pass on their own.
    const submit = document.querySelector('#app form.account button.enter');
    assert(submit, 'login submit button missing');
    submit.click();
    const outcome = await wait(() => {
      const alert = document.querySelector('#app form.account [role="alert"]');
      if (alert) return 'error:' + alert.textContent.trim();
      if (firstPrefs()) return 'stopped on the interests step';
      if (location.hash.startsWith('#/map')) return 'jumped to the destination';
      return null;
    }, 'no navigation or message after submitting the login form', 30000);
    assert(!outcome.startsWith('error:'), 'the real login form rejected the synthetic account: ' + outcome);
    const token = auth.readAuthToken();
    assert(token, 'the login form submitted without storing a token');
    assert(auth.authState.user && auth.authState.user.email === credentials.email,
      'unexpected identity after login: ' + JSON.stringify(auth.authState.user));
    assert(outcome === 'stopped on the interests step', 'a first login did not stop on the interests step: ' + outcome);
    assert(location.hash.startsWith('#/onboarding'), 'a first login left /onboarding before finishing the guide: ' + location.hash);
    results.push('00 the real login form signed in as ' + auth.authState.user.email + ' and stopped on the interests step with the URL still on #/onboarding');

    const before = await readPrefs(token);
    assert(before.status === 200, 'reading preferences before the skip failed: ' + before.status);
    assert(before.body && before.body.onboarding_completed === false,
      'the branch precondition is not a real backend value: ' + JSON.stringify(before.body));
    results.push('01 real GET /preferences/me reported onboarding_completed=false right after the login');

    await wait(() => {
      const form = settingsForm();
      return form && form.querySelectorAll('input[type="checkbox"][value]').length > 0;
    }, 'the interest catalogue never loaded inside the onboarding step');
    const heading = document.querySelector('#app .first-preferences h1');
    assert(heading && heading.textContent.includes('让校园生活更合你心意'), 'the interests step heading is missing');
    const boxes = settingsForm().querySelectorAll('input[type="checkbox"][value]').length;
    assert(skipButton(), 'the "暂时跳过" control is missing on the onboarding step');
    results.push('02 the step rendered its heading, ' + boxes + ' interest checkboxes from the real catalogue, and the skip control');

    skipButton().click();
    const landed = await wait(() => {
      const alert = document.querySelector('#app .first-preferences [role="alert"]');
      if (alert) return 'error:' + alert.textContent.trim();
      if (location.hash.startsWith('#/map')) return location.hash;
      return null;
    }, 'skipping the guide did not leave the onboarding route', 30000);
    assert(!landed.startsWith('error:'), 'skipping the guide failed: ' + landed);
    results.push('03 the "暂时跳过" control saved the skip and navigated to ' + landed);

    const after = await readPrefs(token);
    assert(after.status === 200, 'reading preferences after the skip failed: ' + after.status);
    assert(after.body && after.body.onboarding_completed === true,
      'the skip did not persist onboarding_completed=true: ' + JSON.stringify(after.body));
    results.push('04 real GET /preferences/me reported onboarding_completed=true after the skip');

    // Reset only this synthetic account so the branch stays reachable on the next run; the shared
    // blank-login identity and every other account are left untouched.
    const reset = await fetch(base + '/preferences/me', {
      method: 'PATCH',
      headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ onboarding_completed: false }),
    });
    const resetBody = await json(reset);
    assert(reset.status === 200 && resetBody && resetBody.onboarding_completed === false,
      'resetting the synthetic account failed: ' + reset.status);
    const restored = await readPrefs(token);
    assert(restored.body && restored.body.onboarding_completed === false,
      'the synthetic account did not return to the unfinished state');
    results.push('05 real PATCH /preferences/me put the synthetic account back to onboarding_completed=false for the next run');

    const logout = await fetch(base + '/auth/logout', {
      method: 'POST',
      headers: { Authorization: 'Bearer ' + token },
    });
    assert(logout.status === 204, 'real logout failed: ' + logout.status);
    auth.clearSession();
    assert(auth.readAuthToken() === null, 'stored token survived logout');
    results.push('06 real POST /auth/logout returned 204 and cleared the stored token');

    const stale = await fetch(base + '/auth/me', {
      headers: { Authorization: 'Bearer ' + token, Accept: 'application/json' },
    });
    assert(stale.status === 401, 'revoked token was not rejected: ' + stale.status);
    results.push('07 revoked token got 401 from real GET /auth/me');
    return results;
  } finally {
    location.hash = '#/calendar';
    await sleep(100);
    auth.clearSession();
  }
}
