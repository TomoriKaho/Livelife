// Real-backend notifications chain: no fetch replacement, no synthetic token.
// Preconditions: 127.0.0.1:8000 running with seeded activities (seed-activities.py), CDP 9222,
// Vite 8765, synthetic account from create-onboarding-user.py.
// Flow: favorite a real activity on its detail page -> enable 收藏活动提醒 + 应用内兴趣推荐通知
// in the real settings pane -> save (real PATCH + sync) -> open /notifications -> mark one read.
// The reminder item is scheduled in the plan (deliver_at in the future) so the inbox shows the
// recommendation notices that are already due; the plan itself is asserted through the real API.
export async function verifyNotificationsChain(credentials, activity) {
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
  async function resetPreferences(token) {
    return fetch(base + '/preferences/me', {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json', ...headers(token) },
      body: JSON.stringify({ onboarding_completed: false, reminders: false, recommendations: false }),
    });
  }
  const aid = activity.ids['e2e-activity-01'];
  assert(aid, 'missing seeded activity id');

  auth.clearSession();
  const preset = await mark(true);
  assert(!preset, 'could not prepare the synthetic account: ' + preset);

  let token = null;
  let favorited = false;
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
    token = auth.readAuthToken();
    assert(token, 'the login form submitted without storing a token');
    results.push('00 the real login form signed in as ' + auth.authState.user.email);

    // 01 — favorite the seeded activity on its real detail page
    location.hash = '#/detail?id=' + aid;
    const favButton = await wait(() => {
      const node = document.querySelector('#app .favorite-toggle');
      return node && !node.disabled && node.textContent.trim() === '收藏活动' ? node : null;
    }, 'the favorite button did not become 收藏活动');
    favButton.click();
    await wait(() => {
      const node = document.querySelector('#app .favorite-toggle');
      return node && node.textContent.trim() === '取消收藏' && node.getAttribute('aria-pressed') === 'true' ? node : null;
    }, 'favoriting the activity did not switch the button to 取消收藏', 20000);
    favorited = true;
    results.push('01 detail page 收藏活动 switched to 取消收藏 (real PUT /favorites/activities/{id})');

    // 02 — enable reminders + recommendation notices in the real settings pane
    location.hash = '#/more?pane=permissions';
    await wait(() => document.querySelector('#app .personal-settings form'), 'the notification settings form did not open');
    const checkByText = text => Array.from(document.querySelectorAll('#app label.check'))
      .find(node => node.textContent.includes(text))?.querySelector('input[type="checkbox"]') || null;
    const reminders = await wait(() => checkByText('收藏活动提醒'), 'the 收藏活动提醒 checkbox is missing');
    const recommend = await wait(() => checkByText('应用内兴趣推荐通知'), 'the 应用内兴趣推荐通知 checkbox is missing');
    if (!reminders.checked) reminders.click();
    if (!recommend.checked) recommend.click();
    await sleep(100);
    const save = document.querySelector('#app .personal-settings button.save');
    assert(save, 'the 保存设置 button is missing');
    await wait(() => !save.disabled, '保存设置 stayed disabled');
    save.click();
    await wait(() => (document.querySelector('#app .more-notice')?.textContent || '').includes('通知偏好已保存'),
      'saving the notification preferences was not confirmed', 30000);
    results.push('02 通知设置 enabled 收藏活动提醒 + 应用内兴趣推荐通知 and saved (real PATCH /preferences/me)');

    // 03 — the reminder plan now holds our favorited activity (real sync + plan API)
    const plan = await (await fetch(base + '/notifications/reminder-plan', { headers: headers(token) })).json();
    const planned = (plan.items || []).find(item => item.activity_id === aid);
    assert(planned, 'the reminder plan does not contain the favorited activity');
    assert(Date.parse(planned.at) > Date.now(), 'the planned reminder time is not in the future: ' + planned.at);
    results.push('03 real GET /notifications/reminder-plan scheduled ' + JSON.stringify(planned.title).slice(0, 40) + ' at ' + planned.at + ' (body: ' + planned.body + ')');

    // 04 — open the notifications page: real sync, real inbox with unread notices, mark one read.
    // The resource-timing buffer caps at 250 entries after a long SPA session, so clear it first.
    performance.clearResourceTimings();
    location.hash = '#/notifications';
    await wait(() => document.querySelector('#app .inbox'), 'the notifications page did not render');
    const noticeEls = await wait(() => {
      const els = document.querySelectorAll('#app .notice');
      return els.length > 0 ? els : null;
    }, 'the inbox rendered no notice', 30000);
    assert(requests().some(url => url.includes('/notifications/sync')), 'no real POST /notifications/sync was observed');
    assert(requests().some(url => url.includes('/notifications?offset=')), 'no real GET /notifications was observed');
    const statusBefore = document.querySelector('#app .inbox p')?.textContent || '';
    const unreadBefore = Number((statusBefore.match(/未读\s*(\d+)\s*条/) || [])[1] || 0);
    assert(unreadBefore > 0, 'inbox shows no unread notices: ' + statusBefore);
    results.push('04 /notifications synced and rendered ' + noticeEls.length + ' notice(s), 未读 ' + unreadBefore + ' 条');

    const unreadNotice = Array.from(noticeEls).find(node =>
      Array.from(node.querySelectorAll('button')).some(button => button.textContent.trim() === '标为已读'));
    assert(unreadNotice, 'no unread notice with a 标为已读 button');
    const markBtn = Array.from(unreadNotice.querySelectorAll('button')).find(node => node.textContent.trim() === '标为已读');
    markBtn.click();
    await wait(() => unreadNotice.textContent.includes('已读'), 'the notice was not marked as read');
    await wait(() => {
      const text = document.querySelector('#app .inbox p')?.textContent || '';
      return text.includes('未读 ' + (unreadBefore - 1) + ' 条');
    }, 'the unread counter did not decrease after marking a notice read', 8000);
    results.push('04b 标为已读 on the first notice hit real PUT /notifications/{id}/read and 未读 dropped to ' + (unreadBefore - 1));

    // 05 — logout revokes the token
    const out = await fetch(base + '/auth/logout', { method: 'POST', headers: headers(token) });
    assert(out.status === 204, 'real POST /auth/logout should be 204, got ' + out.status);
    auth.clearSession();
    const revoked = await fetch(base + '/auth/me', { headers: headers(token) });
    assert(revoked.status === 401, 'the revoked token still read /auth/me: ' + revoked.status);
    results.push('05 real POST /auth/logout returned 204 and the old token got 401');
    return results;
  } finally {
    auth.clearSession();
    // cleanup: remove the favorite + reset notification preferences to defaults
    try {
      const login = await fetch(base + '/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: credentials.email, password: credentials.password, remember: false }),
      });
      const body = await json(login);
      if (login.status === 200 && body && body.access_token) {
        if (favorited) await fetch(base + '/favorites/activities/' + aid, { method: 'DELETE', headers: headers(body.access_token) });
        await resetPreferences(body.access_token);
        await fetch(base + '/auth/logout', { method: 'POST', headers: headers(body.access_token) });
      }
    } catch { /* best-effort cleanup */ }
  }
}
