// Real-backend Agent chat chain: no fetch replacement, no synthetic token.
// Preconditions: backend on 127.0.0.1:8000 with AGENT_SESSION_SECRET and an OpenAI-compatible
//   endpoint configured (local e2e stub at 127.0.0.1:8899 in this run), CDP 9222, Vite 8765.
// The synthetic account is temporarily marked onboarding_completed=true so a real login lands in
// the app; it is reset to false afterwards.
export async function verifyAgentChatChain(credentials) {
  const auth = await import('/src/api/auth.ts');
  const { getApiBaseUrl } = await import('/src/platform/web.ts');
  const base = getApiBaseUrl().replace(/\/+$/, '');
  const results = [];
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const assert = (condition, message) => { if (!condition) throw new Error(message); };
  async function wait(check, label, timeout = 30000) {
    const until = Date.now() + timeout;
    while (Date.now() < until) { const value = check(); if (value) return value; await sleep(50); }
    throw new Error(label);
  }
  const json = response => response.json().catch(() => null);
  const headers = token => ({ Authorization: 'Bearer ' + token, Accept: 'application/json' });
  function fill(node, value) {
    node.focus();
    const proto = node instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(node, value);
    node.dispatchEvent(new Event('input', { bubbles: true }));
    node.dispatchEvent(new Event('change', { bubbles: true }));
  }
  const question = '北京大学图书馆周末读书会什么时候在哪里举办？';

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

  let sessionId = null;
  let token = null;
  try {
    // 00 — guest goes to the login guide, then the real login form signs in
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
    results.push('00 the real login form signed in as ' + auth.authState.user.email + ' and landed on ' + landed);

    // 01 — open the real Agent page: its session bootstrap hits the real backend
    performance.clearResourceTimings();
    location.hash = '#/agent';
    await wait(() => document.querySelector('#app .agent-page') && document.querySelector('#app textarea'),
      'the agent page or composer did not render');
    await wait(() => document.querySelector('#app .send-button') && !document.querySelector('#app .send-button').disabled,
      'the send button stayed disabled on an empty page', 5000).catch(() => null);
    results.push('01 #/agent rendered the real composer (textarea + .send-button) with no fetch replacement');

    // 02 — type a question into the real composer and send it
    const editor = document.querySelector('#app textarea');
    fill(editor, question);
    await wait(() => {
      const button = document.querySelector('#app .send-button');
      return button && !button.disabled ? button : null;
    }, 'the send button did not become enabled after typing', 10000);
    performance.clearResourceTimings();
    document.querySelector('#app .send-button').click();
    await wait(() => document.querySelectorAll('#app .message-user').length === 1, 'the user message was not appended');
    assert(editor.value === '', 'the draft was not cleared after sending');
    const userText = document.querySelector('#app .message-user .message-bubble')?.textContent || '';
    assert(userText.includes('周末读书会'), 'the user bubble does not show the question: ' + userText);
    results.push('02 the real composer sent the question and rendered exactly one user message');

    // 03 — the assistant reply streams in from the real backend and finishes
    await wait(() => {
      const bubble = document.querySelector('#app .message-agent .message-bubble');
      return bubble && bubble.textContent.includes('读书会') ? bubble : null;
    }, 'the streamed assistant answer never rendered (expected the seeded activity title)', 40000);
    const bubble = document.querySelector('#app .message-agent .message-bubble');
    const answer = bubble.textContent.trim();
    assert(answer.includes('北京大学图书馆'), 'the answer does not mention the retrieved location: ' + answer);
    assert(answer.includes('[S1]'), 'the answer has no inline [S1] citation marker: ' + answer);
    await wait(() => document.querySelectorAll('#app .rating-action').length >= 2,
      'the assistant message never reached the completed state (rating actions missing)', 20000);
    assert(!document.querySelector('#app .thinking-message'), 'the thinking indicator stayed after completion');
    results.push('03 the streamed answer completed with ' + answer.length + ' chars: ' + answer.slice(0, 68));

    // 04 — retrieval citations rendered as real links to the seeded source
    const citation = document.querySelector('#app .citation-link');
    assert(citation, 'no citation link was rendered');
    const href = citation.getAttribute('href') || '';
    assert(href.startsWith('https://example.invalid/e2e/activity/'), 'the citation href is not the seeded source: ' + href);
    results.push('04 the citation link points at the seeded source ' + href);

    // 05 — real cross-origin requests: session creation + streaming endpoint
    const entries = performance.getEntriesByType('resource').map(entry => entry.name);
    const streamEntry = entries.find(name => name.includes('/agent/sessions/') && name.includes('/messages/stream'));
    assert(streamEntry, 'no real /messages/stream request was recorded: ' + JSON.stringify(entries.slice(-8)));
    const apiOrigin = new URL(base).origin;
    assert(apiOrigin !== location.origin, 'the API origin equals the page origin; expected a real cross-origin call');
    assert(streamEntry.startsWith(apiOrigin + '/'), 'the stream request did not go to the real backend: ' + streamEntry);
    const sessionMatch = streamEntry.match(/\/agent\/sessions\/([0-9a-f-]{36})\/messages\/stream/);
    assert(sessionMatch, 'could not read the session id from ' + streamEntry);
    sessionId = sessionMatch[1];
    results.push('05 page ' + location.origin + ' streamed from real backend ' + apiOrigin + ' (session ' + sessionId.slice(0, 8) + '…)');

    // 06 — the conversation persisted: real GET /agent/sessions/{id} returns both messages
    const convResponse = await fetch(base + '/agent/sessions/' + sessionId, { headers: headers(token) });
    assert(convResponse.status === 200, 'real GET /agent/sessions/{id} failed: ' + convResponse.status);
    const conv = await convResponse.json();
    const messages = conv.messages || [];
    assert(messages.length >= 2, 'the persisted conversation has fewer than 2 messages: ' + messages.length);
    const userMessage = messages.find(message => message.role === 'user');
    const agentMessage = messages.find(message => message.role === 'assistant');
    assert(userMessage && (userMessage.content || '').includes('周末读书会'), 'the persisted user message is missing');
    assert(agentMessage && (agentMessage.content || '').includes('读书会') && (agentMessage.content || '').includes('北京大学图书馆'),
      'the persisted assistant answer is missing');
    results.push('06 real GET /agent/sessions/{id} returned ' + messages.length + ' messages; assistant content persisted');

    // 07 — the history drawer lists the same session from the real backend
    const listResponse = await fetch(base + '/agent/sessions', { headers: headers(token) });
    assert(listResponse.status === 200, 'real GET /agent/sessions failed: ' + listResponse.status);
    const list = await listResponse.json();
    const listed = (list.items || []).find(item => item.session_id === sessionId);
    assert(listed, 'the new session is not listed in GET /agent/sessions');
    results.push('07 real GET /agent/sessions listed the conversation (title ' + JSON.stringify(listed.title) + ')');

    // 08 — delete the test conversation through the real API, then logout
    const removed = await fetch(base + '/agent/sessions/' + sessionId, { method: 'DELETE', headers: headers(token) });
    assert(removed.status === 204, 'real DELETE /agent/sessions/{id} should be 204, got ' + removed.status);
    sessionId = null;
    const out = await fetch(base + '/auth/logout', { method: 'POST', headers: headers(token) });
    assert(out.status === 204, 'real POST /auth/logout should be 204, got ' + out.status);
    auth.clearSession();
    const revoked = await fetch(base + '/auth/me', { headers: headers(token) });
    assert(revoked.status === 401, 'the revoked token still read /auth/me: ' + revoked.status);
    results.push('08 real DELETE removed the session (204), logout 204, old token got 401');
    return results;
  } finally {
    try {
      if (sessionId && token) await fetch(base + '/agent/sessions/' + sessionId, { method: 'DELETE', headers: headers(token) });
    } catch (_) { /* best effort cleanup */ }
    auth.clearSession();
    const restored = await mark(false);
    if (restored) results.push('note: could not reset the synthetic account: ' + restored);
  }
}
