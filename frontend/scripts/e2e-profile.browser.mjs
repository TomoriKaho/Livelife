// Real-backend profile chain: no fetch replacement, no synthetic token.
// Preconditions: 127.0.0.1:8000 running, CDP 9222, Vite 8765, and the local synthetic account from
//   backend/.venv/Scripts/python.exe tests/e2e/support/create-onboarding-user.py
// The account is temporarily marked onboarding_completed=true so a real login lands on the app;
// it is reset to false afterwards so the onboarding chain stays reachable.
export async function verifyProfileChain(credentials) {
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
  const form = () => document.querySelector('#app .profile-form');
  const saveButton = () => {
    const box = form();
    if (!box) return null;
    return Array.from(box.querySelectorAll('button')).find(node => /保存资料/.test(node.textContent.trim())) || null;
  };
  const readProfile = async token => {
    const response = await fetch(base + '/profile/me', { headers: headers(token) });
    return { status: response.status, body: await json(response) };
  };

  function fillLogin() {
    const email = document.querySelector('#app #account-email');
    const password = document.querySelector('#app #account-password');
    assert(email && password, 'login inputs are missing');
    fill(email, credentials.email);
    fill(password, credentials.password);
    const submit = document.querySelector('#app form.account button.enter');
    assert(submit, 'login submit button missing');
    submit.click();
  }

  async function waitLoginOutcome() {
    const outcome = await wait(() => {
      const alert = document.querySelector('#app form.account [role="alert"]');
      if (alert) return 'error:' + alert.textContent.trim();
      if (document.querySelector('#app .first-preferences')) return 'stopped on the guide';
      if (location.hash.startsWith('#/map') || location.hash.startsWith('#/more')) return location.hash;
      return null;
    }, 'no navigation or message after submitting the login form', 30000);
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
    // 00 — guest on a protected pane is sent to the login guide with the return target
    location.hash = '#/more?pane=profile';
    const guide = await wait(() => (location.hash.startsWith('#/onboarding') ? location.hash : null),
      'a guest opening the profile pane was not sent to the login guide');
    assert(guide.includes('returnTo='), 'the login guide URL carries no returnTo: ' + guide);
    results.push('00 guest /more?pane=profile was sent to ' + guide.slice(0, 80));

    // 01 — real login through the product's own form
    await wait(() => document.querySelector('#app form.account'), 'the login form did not render');
    fillLogin();
    const landed = await waitLoginOutcome();
    const token = auth.readAuthToken();
    assert(token, 'the login form submitted without storing a token');
    results.push('01 the real login form signed in as ' + auth.authState.user.email + ' and landed on ' + landed);

    // 02 — the profile pane opens the editor with the account's real saved values
    location.hash = '#/more?pane=profile';
    const nickname = await wait(() => document.querySelector('#app input[aria-label="昵称"]'),
      'the profile editor did not open after loading the real profile');
    const before = await readProfile(token);
    assert(before.status === 200, 'real GET /profile/me failed: ' + before.status);
    assert(nickname.value === before.body.display_name,
      'the editor did not show the saved display name: ' + JSON.stringify(nickname.value));
    results.push('02 /more?pane=profile opened the editor prefilled with the real display_name ' + JSON.stringify(before.body.display_name));

    // 03 — edit nickname, bio and avatar through the real form, then save
    const newName = 'E2E 资料 ' + String(Date.now()).slice(-5);
    const newBio = '端到端测试保存的简介';
    fill(nickname, newName);
    fill(document.querySelector('#app textarea[aria-label="个人介绍"]'), newBio);
    const star = document.querySelector('#app button[aria-label="选择小星星头像"]');
    assert(star, 'avatar option 小星星 is missing');
    star.click();
    await wait(() => star.getAttribute('aria-pressed') === 'true', 'avatar choice did not apply');
    saveButton().click();
    const saved = await wait(() => {
      const alertEl = document.querySelector('#app .profile-form [role="alert"]');
      if (alertEl) return 'error:' + alertEl.textContent.trim();
      if (!document.querySelector('#app .profile-form') && document.querySelector('#app .profile-header h1')) return 'saved';
      return null;
    }, 'saving the profile did not return to the header or show an error', 30000);
    assert(!saved.startsWith('error:'), 'the real profile save reported an error: ' + saved);
    const header = document.querySelector('#app .profile-header h1');
    assert(header && header.textContent.includes(newName), 'the header did not show the new nickname');
    results.push('03 the real form PATCHed /profile/me and the header shows ' + newName);

    // 04 — the real GET returns exactly what was saved
    const after = await readProfile(token);
    assert(after.status === 200, 'real GET /profile/me after save failed: ' + after.status);
    assert(after.body.display_name === newName, 'display_name did not persist: ' + after.body.display_name);
    assert(after.body.bio === newBio, 'bio did not persist: ' + after.body.bio);
    assert(after.body.avatar_id === 'star', 'avatar_id did not persist: ' + after.body.avatar_id);
    results.push('04 real GET /profile/me returned display_name, bio and avatar_id=star as saved');

    // 05 — re-mount the page: the saved profile is read back from the server, not from memory
    location.hash = '#/map';
    await sleep(200);
    location.hash = '#/more';
    await wait(() => {
      const node = document.querySelector('#app .profile-header h1');
      return node && node.textContent.includes(newName) ? node : null;
    }, 'the saved nickname did not survive a re-mount');
    results.push('05 a fresh /more mount read the saved nickname back from the real backend');

    // 06 — restore the original profile values (display_name may be empty at first; PATCH cannot set it empty)
    const restore = {};
    if (before.body.display_name) restore.display_name = before.body.display_name;
    restore.bio = before.body.bio;
    restore.avatar_id = before.body.avatar_id;
    const back = await fetch(base + '/profile/me', {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json', ...headers(token) },
      body: JSON.stringify(restore),
    });
    assert(back.status === 200, 'restoring the synthetic profile failed: ' + back.status);
    results.push('06 real PATCH restored bio/avatar' + (before.body.display_name ? '/display_name' : '') +
      (before.body.display_name ? '' : ' (the original display_name was empty and PATCH cannot clear it)'));

    // 07 — logout revokes the token
    const out = await fetch(base + '/auth/logout', { method: 'POST', headers: headers(token) });
    assert(out.status === 204, 'real POST /auth/logout should be 204, got ' + out.status);
    auth.clearSession();
    const revoked = await fetch(base + '/profile/me', { headers: headers(token) });
    assert(revoked.status === 401, 'the revoked token still read the profile: ' + revoked.status);
    results.push('07 real POST /auth/logout returned 204 and the old token got 401 on GET /profile/me');
    return results;
  } finally {
    auth.clearSession();
    const restored = await mark(false);
    if (restored) results.push('note: could not reset the synthetic account: ' + restored);
  }
}
