// Real-backend article bookmark chain (use case 8): no fetch replacement, no synthetic token.
// Preconditions: backend 127.0.0.1:8000, Vite 8765, CDP 9222, synthetic account, seeded articles.
// The synthetic account is temporarily marked onboarding_completed=true so a real login lands in
// the app; it is reset to false afterwards.
export async function verifyArticleBookmarksChain(credentials) {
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
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(node, value);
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

  auth.clearSession();
  const preset = await mark(true);
  assert(!preset, 'could not prepare the synthetic account: ' + preset);

  let savedId = null;
  let token = null;
  try {
    // 00 — guest sees the login entry instead of a bookmark button
    location.hash = '#/interests';
    await wait(() => document.querySelector('#app .feed-card'), 'the public feed did not render');
    const guestCard = document.querySelector('#app .feed-card');
    const guestLink = Array.from(guestCard.querySelectorAll('a')).find(node => /登录后收藏文章/.test(node.textContent));
    assert(guestLink, 'a guest card has no 登录后收藏文章 entry');
    assert((guestLink.getAttribute('href') || '').includes('/onboarding'), 'the guest link does not point to /onboarding: ' + guestLink.getAttribute('href'));
    results.push('00 guest #/interests rendered a card with the 登录后收藏文章 link to ' + guestLink.getAttribute('href'));

    // 01 — real login through the product's own form
    location.hash = '#/onboarding';
    await wait(() => document.querySelector('#app form.account'), 'the login form did not render');
    fill(document.querySelector('#app #account-email'), credentials.email);
    fill(document.querySelector('#app #account-password'), credentials.password);
    document.querySelector('#app form.account button.enter').click();
    const landed = await wait(() => {
      const alert = document.querySelector('#app form.account [role="alert"]');
      if (alert) return 'error:' + alert.textContent.trim();
      if (location.hash.startsWith('#/map') || location.hash.startsWith('#/more')) return location.hash;
      return null;
    }, 'no navigation or message after submitting the login form');
    assert(!landed.startsWith('error:'), 'the real login form rejected the synthetic account: ' + landed);
    token = auth.readAuthToken();
    assert(token, 'the login form submitted without storing a token');
    results.push('01 the real login form signed in as ' + auth.authState.user.email + ' and landed on ' + landed);

    // 02 — signed-in feed shows real 收藏文章 buttons once membership is read
    performance.clearResourceTimings();
    location.hash = '#/interests';
    const firstCard = await wait(() => {
      const card = document.querySelector('#app .feed-card');
      if (!card) return null;
      const button = card.querySelector('button[aria-label^="收藏文章："]');
      return button && !button.disabled ? card : null;
    }, 'the signed-in feed never showed an enabled 收藏文章 button');
    const title = firstCard.querySelector('h3').textContent.trim();
    assert(title && title !== '未提供标题', 'the first card has no real title: ' + title);
    results.push('02 signed-in #/interests loaded real articles and an enabled 收藏文章 button for ' + JSON.stringify(title));

    // 03 — click the real 收藏文章 button: PUT /favorites/articles/{id}
    const button = firstCard.querySelector('button[aria-label^="收藏文章："]');
    button.click();
    await wait(() => {
      const node = firstCard.querySelector('button[aria-label^="取消收藏文章："]');
      return node && node.getAttribute('aria-pressed') === 'true' && !node.disabled ? node : null;
    }, 'the bookmark button never switched to 取消文章收藏 (PUT might have failed)');
    results.push('03 the card button switched to 取消文章收藏 with aria-pressed=true');

    // 04 — the real GET /favorites/articles returns the saved article
    const listResponse = await fetch(base + '/favorites/articles?limit=20&offset=0', { headers: headers(token) });
    assert(listResponse.status === 200, 'real GET /favorites/articles failed: ' + listResponse.status);
    const list = await listResponse.json();
    const saved = (list.items || []).find(item => item.title === title);
    assert(saved, 'the saved article is not in real GET /favorites/articles: ' + JSON.stringify((list.items || []).map(i => i.title)));
    savedId = saved.id;
    results.push('04 real GET /favorites/articles returned the saved article (id ' + savedId.slice(0, 8) + '…, total ' + list.total + ')');

    // 05 — the 我的文章收藏 tab shows it from the backend
    const savedTab = Array.from(document.querySelectorAll('#app .views button')).find(node => node.textContent.includes('我的文章收藏'));
    assert(savedTab, 'the 我的文章收藏 tab is missing');
    savedTab.click();
    await wait(() => {
      const section = document.querySelector('#app section[aria-label="我的文章收藏"]');
      if (!section) return null;
      const heading = section.querySelector('.feed-card h3');
      const hint = section.textContent.includes('共 1 条');
      return heading && heading.textContent.includes(title) && hint ? section : null;
    }, 'the saved view did not list the saved article with 共 1 条');
    results.push('05 switching to 我的文章收藏 listed the saved article and showed 共 1 条');

    // 06 — remove it through the real UI: DELETE /favorites/articles/{id}
    const section = document.querySelector('#app section[aria-label="我的文章收藏"]');
    const removeButton = section.querySelector('button[aria-label^="取消收藏文章"]');
    assert(removeButton, 'no 取消文章收藏 button inside the saved view');
    removeButton.click();
    await wait(() => {
      const box = document.querySelector('#app section[aria-label="我的文章收藏"]');
      return box && box.textContent.includes('共 0 条') && box.textContent.includes('还没有收藏文章') ? box : null;
    }, 'the saved view did not become empty after removing the bookmark');
    assert(!document.querySelector('#app section[aria-label="我的文章收藏"] .feed-card'), 'a card is still shown after removing the bookmark');
    results.push('06 the UI removed the bookmark: 我的文章收藏 shows 共 0 条 and 还没有收藏文章');

    // 07 — real status endpoint agrees it is no longer saved
    const statusResponse = await fetch(base + '/favorites/articles/status', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...headers(token) },
      body: JSON.stringify({ ids: [savedId] }),
    });
    assert(statusResponse.status === 200, 'real POST /favorites/articles/status failed: ' + statusResponse.status);
    const status = await statusResponse.json();
    assert(Array.isArray(status.saved_ids) && status.saved_ids.length === 0, 'the article is still reported saved: ' + JSON.stringify(status));
    results.push('07 real POST /favorites/articles/status reports saved_ids=[] after removal');

    // 08 — real cross-origin requests happened on the backend
    const entries = performance.getEntriesByType('resource').map(entry => entry.name);
    const apiOrigin = new URL(base).origin;
    assert(apiOrigin !== location.origin, 'the API origin equals the page origin; expected a real cross-origin call');
    assert(entries.some(name => name.startsWith(apiOrigin + '/favorites/articles/' + savedId)), 'no real PUT/DELETE resource entry for ' + savedId);
    assert(entries.some(name => name.includes('/favorites/articles?limit=20')), 'no real GET /favorites/articles list request recorded');
    assert(entries.some(name => name.includes('/favorites/articles/status')), 'no real status batch request recorded');
    results.push('08 page ' + location.origin + ' called real backend ' + apiOrigin + ' for PUT/DELETE, list and status');
    savedId = null;

    // 09 — logout revokes the token
    const out = await fetch(base + '/auth/logout', { method: 'POST', headers: headers(token) });
    assert(out.status === 204, 'real POST /auth/logout should be 204, got ' + out.status);
    auth.clearSession();
    const revoked = await fetch(base + '/auth/me', { headers: headers(token) });
    assert(revoked.status === 401, 'the revoked token still read /auth/me: ' + revoked.status);
    results.push('09 real POST /auth/logout returned 204 and the old token got 401');
    return results;
  } finally {
    try {
      if (savedId && token) await fetch(base + '/favorites/articles/' + savedId, { method: 'DELETE', headers: headers(token) });
    } catch (_) { /* best effort cleanup */ }
    auth.clearSession();
    const restored = await mark(false);
    if (restored) results.push('note: could not reset the synthetic account: ' + restored);
  }
}
