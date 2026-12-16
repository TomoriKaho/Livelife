// Real-backend chain in an isolated Vite tab: no fetch replacement, no synthetic token.
// Preconditions: 127.0.0.1:8000 running with AUTH_TEST_LOGIN_ENABLED=true, CDP on 9222, Vite on 8765.
// The blank-login identity (builtin-test@livelife.invalid) is shared and must not hold private data,
// so this script only reads favorites, never writes them, and clears the session before returning.
export async function verifyRealFavoritesChain() {
  const auth = await import('/src/api/auth.ts');
  const { favorites } = await import('/src/state/favorites.ts');
  const { getApiBaseUrl } = await import('/src/platform/web.ts');
  const base = getApiBaseUrl().replace(/\/+$/, '');
  const results = [];
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const json = response => response.json().catch(() => null);
  const assert = (condition, message) => { if (!condition) throw new Error(message); };
  async function wait(check, label, timeout = 20000) {
    const until = Date.now() + timeout;
    while (Date.now() < until) { const value = check(); if (value) return value; await sleep(50); }
    throw new Error(label);
  }
  // A session revision bump can reset the pane query, so re-apply the target a few times.
  async function applyTarget(target) {
    for (let i = 0; i < 6; i += 1) {
      location.hash = '#' + target;
      await sleep(250);
      if (location.hash.includes('pane=favorites')) return true;
    }
    return false;
  }
  auth.clearSession();
  try {
    location.hash = '#/more';
    // The guest header is the top-level /more anchor; .guest-guide only exists inside pane=account.
    await wait(() => document.querySelector('#app .guest-header'), 'guest header missing');
    assert(!document.querySelector('#app .guest-header h1')?.textContent.includes('燕园'), 'guest state renders the sample identity');
    assert(!document.querySelector('#app .account-info, #app .edit-profile'), 'guest page offers account controls');
    results.push('00 guest /more shows the guest header and no sample identity');

    const entry = await wait(() => document.querySelector('.favorites-entry'), 'favorites entry missing');
    entry.click();
    const hash = await wait(() => (location.hash.includes('/onboarding') ? location.hash : null), 'onboarding did not open');
    // returnTo is unencoded and itself contains '?', so take everything after the first '?'.
    const returnToValue = new URLSearchParams(hash.slice(hash.indexOf('?') + 1)).get('returnTo') || '';
    assert(returnToValue === '/more?pane=favorites', 'returnTo mismatch: ' + returnToValue);
    results.push('01 guest favorites entry opened /onboarding with returnTo=' + returnToValue);

    // 02 submit the real login form. The shared blank-login identity cannot be typed into the
    // required inputs, so HTML5 validation is bypassed on this form only; the Vue submit handler,
    // the real POST /auth/login and the post-login navigation stay the product's own code paths.
    const form = await wait(() => document.querySelector('form.account'), 'login form missing');
    form.noValidate = true;
    const submitButton = document.querySelector('form.account .enter');
    assert(submitButton, 'login submit button missing');
    submitButton.click();
    // The onboarding URL already carries returnTo=/more?pane=favorites in its hash, so a plain
    // includes('pane=favorites') matches before the login finishes; require the /more route itself.
    const outcome = await wait(() => {
      const alert = document.querySelector('form.account [role="alert"]');
      if (alert) return 'error:' + alert.textContent.trim();
      if (location.hash.startsWith('#/more?pane=favorites')) return 'returned to the target pane';
      if (document.querySelector('.first-preferences')) return 'entered the interests step';
      return null;
    }, 'no navigation or message after submitting the login form', 25000);
    assert(!outcome.startsWith('error:'), 'login form submit failed: ' + outcome);
    const token = auth.readAuthToken();
    assert(token, 'login form submit did not store a token');
    assert(auth.authState.user && auth.authState.user.email === 'builtin-test@livelife.invalid', 'unexpected identity after submit: ' + JSON.stringify(auth.authState.user));
    results.push('02 login form submit stored a session for ' + auth.authState.user.email + ' -> ' + outcome);

    // The automatic jump only fires once onboarding is completed, so a first login can legitimately
    // stop on the interests step; when that happens the target is replayed and the gap is recorded.
    let note = 'login navigation returned to /more?pane=favorites by itself';
    if (!outcome.startsWith('returned')) {
      assert(await applyTarget(returnToValue), 'returnTo target never applied: ' + location.hash);
      note = 'first login stopped on the interests step, so the automatic jump was not exercised; the returnTo target was replayed';
    }
    await wait(() => document.querySelector('.favorites-list, .empty-favorites, .guest-guide'), 'favorites panel did not render');
    await favorites.load();

    const listResponse = await fetch(base + '/favorites/activities?status=upcoming&limit=20', {
      headers: { Authorization: 'Bearer ' + token, Accept: 'application/json' },
    });
    const list = await json(listResponse);
    assert(listResponse.status === 200, 'real favorites read failed: ' + listResponse.status);
    assert(list && Array.isArray(list.items), 'real favorites payload has no items array');
    results.push('03 ' + note + '; real GET /favorites/activities returned 200 with ' + list.items.length + ' items');

    const logout = await fetch(base + '/auth/logout', {
      method: 'POST',
      headers: { Authorization: 'Bearer ' + token },
    });
    assert(logout.status === 204, 'real logout failed: ' + logout.status);
    auth.clearSession();
    assert(auth.readAuthToken() === null, 'stored token survived logout');
    results.push('04 real POST /auth/logout returned 204 and cleared the stored token');

    const stale = await fetch(base + '/auth/me', {
      headers: { Authorization: 'Bearer ' + token, Accept: 'application/json' },
    });
    assert(stale.status === 401, 'revoked token was not rejected: ' + stale.status);
    results.push('05 revoked token got 401 from real GET /auth/me');
    return results;
  } finally {
    location.hash = '#/calendar';
    await sleep(100);
    auth.clearSession();
  }
}
