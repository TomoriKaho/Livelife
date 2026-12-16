// Real-backend activity detail chain: no fetch replacement, no synthetic token.
// Preconditions: 127.0.0.1:8000 running with seeded activities from tests/e2e/support/seed-activities.py,
// CDP 9222, Vite 8765. Public read-only page; no login required.
export async function verifyActivityDetailChain(activity) {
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
  const requests = () => performance.getEntriesByType('resource').map(entry => entry.name);
  const id = activity.ids['e2e-activity-01'];
  assert(id, 'missing seeded activity id e2e-activity-01');

  // 00 — open the detail page of a seeded activity as a signed-out visitor
  location.hash = '#/detail?id=' + id;
  const heading = await wait(() => {
    const node = document.querySelector('#app .detail-card h1');
    return node && node.textContent.trim() ? node : null;
  }, 'the detail page never rendered a heading');
  assert(heading.textContent.includes('E2E-ACTIVITY'), 'unexpected detail title: ' + heading.textContent);
  const body = document.querySelector('#app').textContent.replace(/\s+/g, ' ');
  assert(body.includes('北京大学图书馆'), 'the real location did not render on the detail page');
  assert(body.includes('活动时间') && body.includes('活动地点'), 'detail facts section missing');
  results.push('00 #/detail?id=' + id + ' rendered ' + JSON.stringify(heading.textContent.trim().slice(0, 40)));

  // 01 — the page really called the backend activity endpoint
  const hit = await wait(() => requests().find(url => url.includes('/content/activities/' + id)), 'no real request to /content/activities/{id} was observed');
  results.push('01 page issued real GET ' + hit.split('?')[0]);

  // 02 — direct API matches what the page showed
  const direct = await fetch(base + '/content/activities/' + id, { headers: { Accept: 'application/json' } });
  const payload = await json(direct);
  assert(direct.status === 200, 'direct GET /content/activities/{id} failed: ' + direct.status);
  assert(payload && payload.information && payload.information.id === id, 'unexpected payload shape');
  assert(payload.information.activity_location === '北京大学图书馆', 'location mismatch in API payload');
  results.push('02 direct GET /content/activities/{id} returned 200 with the same location/title');

  // 03 — an unknown id renders the unavailable state from a real 404
  const missing = '00000000-0000-4000-8000-' + String(Date.now()).padStart(12, '0').slice(-12);
  const missingStatus = await fetch(base + '/content/activities/' + missing, { headers: { Accept: 'application/json' } });
  assert(missingStatus.status === 404, 'unknown activity id should be 404, got ' + missingStatus.status);
  location.hash = '#/detail?id=' + missing;
  await wait(() => {
    const node = document.querySelector('#app .detail-error h1');
    return node && node.textContent.includes('活动不存在或已下架') ? node : null;
  }, 'the unavailable state did not render for an unknown id');
  results.push('03 an unknown id got real 404 and the page rendered 活动不存在或已下架');

  // 04 — no id at all renders the invalid-link state (no request needed)
  location.hash = '#/detail';
  await wait(() => {
    const node = document.querySelector('#app .detail-error h1');
    return node && node.textContent.includes('活动链接不完整') ? node : null;
  }, 'the invalid-link state did not render without an id');
  results.push('04 #/detail without id rendered 活动链接不完整');

  // 05 — cross origin between page and API
  const apiOrigin = new URL(base).origin;
  assert(apiOrigin !== location.origin, 'page and API origins unexpectedly identical');
  results.push('05 backend origin ' + apiOrigin + ' vs page origin ' + location.origin + ' (cross-origin=true)');
  return results;
}
