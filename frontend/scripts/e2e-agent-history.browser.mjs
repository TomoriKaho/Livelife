// Real-backend agent-history chain: no fetch replacement, no synthetic token.
// Preconditions: 127.0.0.1:8000 running with AGENT_SESSION_SECRET set (else /agent/sessions is 503),
// CDP 9222, Vite 8765, synthetic account from create-onboarding-user.py.
// The chain creates one empty conversation through the real API (a real user session), then checks
// that /agent lists it from the backend and opens it. It cannot send a message: no LLM is configured.
export async function verifyAgentHistoryChain(credentials) {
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

  let createdId = null;
  try {
    // 00 — precondition: a real conversation exists for this account (created through the real API)
    const seedLogin = await fetch(base + '/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email: credentials.email, password: credentials.password, remember: false }),
    });
    const seedBody = await json(seedLogin);
    assert(seedLogin.status === 200 && seedBody && seedBody.access_token, 'precondition login failed: ' + seedLogin.status);
    const seedCreate = await fetch(base + '/agent/sessions', { method: 'POST', headers: headers(seedBody.access_token) });
    const created = await json(seedCreate);
    assert(seedCreate.status === 201 && created && created.session_id, 'could not create a real agent session: ' + seedCreate.status + ' ' + JSON.stringify(created));
    createdId = created.session_id;
    await fetch(base + '/auth/logout', { method: 'POST', headers: headers(seedBody.access_token) });
    results.push('00 precondition: created a real conversation ' + createdId + ' via POST /agent/sessions');

    // 01 — real login through the product's form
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
    results.push('01 the real login form signed in as ' + auth.authState.user.email);

    // 02 — open the Agent page and the history drawer; the list comes from the real backend
    location.hash = '#/agent';
    await wait(() => document.querySelector('#app .agent-page'), 'the Agent page did not render');
    results.push('02 #/agent rendered for a signed-in user');

    const trigger = await wait(() => document.querySelector('#app .history-button'), 'the history button is missing');
    trigger.click();
    await wait(() => document.querySelector('#app .history-drawer'), 'the history drawer did not open');
    const item = await wait(() => Array.from(document.querySelectorAll('#app .history-item'))
      .find(node => node.textContent.includes('新的对话')), 'the created conversation did not appear in the drawer', 20000);
    assert(requests().some(url => url.includes('/agent/sessions')), 'no real GET /agent/sessions request was observed');
    results.push('03 drawer listed the real conversation 新的对话 (real GET /agent/sessions observed)');

    // 03 — search the history through the real backend
    const input = document.querySelector('#app .history-search input');
    assert(input, 'the history search input is missing');
    fill(input, '新的对话');
    document.querySelector('#app .history-search button[type="submit"]').click();
    await wait(() => requests().some(url => url.includes('/agent/sessions') && url.includes('query=')), 'search did not hit the real backend');
    await wait(() => Array.from(document.querySelectorAll('#app .history-item'))
      .find(node => node.textContent.includes('新的对话')), 'search results lost the conversation');
    results.push('04 searching the history issued a real GET /agent/sessions?query=… and kept the match');

    // 04 — clicking the conversation opens it from the real backend
    Array.from(document.querySelectorAll('#app .history-item')).find(node => node.textContent.includes('新的对话')).click();
    await wait(() => requests().some(url => url.includes('/agent/sessions/' + createdId)), 'opening the conversation did not GET /agent/sessions/{id}');
    await wait(() => !document.querySelector('#app .history-drawer'), 'the drawer did not close after selecting a conversation', 8000);
    assert(!(document.querySelector('#app [role="alert"]')?.textContent || '').includes('失败'), 'the conversation page showed an error');
    results.push('05 clicking the conversation loaded GET /agent/sessions/' + createdId + ' with no error');

    // 05 — logout revokes the token
    const out = await fetch(base + '/auth/logout', { method: 'POST', headers: headers(token) });
    assert(out.status === 204, 'real POST /auth/logout should be 204, got ' + out.status);
    auth.clearSession();
    const revoked = await fetch(base + '/auth/me', { headers: headers(token) });
    assert(revoked.status === 401, 'the revoked token still read /auth/me: ' + revoked.status);
    results.push('06 real POST /auth/logout returned 204 and the old token got 401');
    return results;
  } finally {
    auth.clearSession();
    // cleanup: delete the conversation created for this chain (API only, own account)
    if (createdId) {
      try {
        const login = await fetch(base + '/auth/login', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ email: credentials.email, password: credentials.password, remember: false }),
        });
        const body = await json(login);
        if (login.status === 200 && body && body.access_token) {
          await fetch(base + '/agent/sessions/' + createdId, { method: 'DELETE', headers: headers(body.access_token) });
          await fetch(base + '/auth/logout', { method: 'POST', headers: headers(body.access_token) });
        }
      } catch { /* best-effort cleanup */ }
    }
    const restored = await mark(false);
    if (restored) results.push('note: could not reset the synthetic account: ' + restored);
  }
}
