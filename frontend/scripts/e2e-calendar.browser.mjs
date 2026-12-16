// Real-backend calendar chain: no fetch replacement, no synthetic token.
// Preconditions: uvicorn on 8000, Vite on 8765, CDP 9222. The local dev DB has no activities,
// so this chain proves the real request path and the empty-state rendering, not card content.
export async function verifyCalendarChain() {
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

  const pageRequests = () => performance.getEntriesByType('resource')
    .filter(e => e.name.includes('/content/calendar')).map(e => e.name);

  location.hash = '#/calendar';
  await wait(() => document.querySelector('#app .calendar-page'), 'the calendar page did not render');
  results.push('00 /calendar rendered for a signed-out visitor with no token');

  await wait(() => pageRequests().length > 0, 'no real /content/calendar request was observed', 30000);
  results.push('01 real GET ' + pageRequests()[0].split('?')[0] + ' was issued by the page');

  await sleep(2500);
  const bodyText = document.querySelector('#app').textContent.replace(/\s+/g, ' ').trim();
  results.push('02 page text after load: ' + bodyText.slice(0, 180));

  const direct = await fetch(base + '/content/calendar?start=2026-12-01&end=2027-01-01&limit=5', { headers: { Accept: 'application/json' } });
  const body = await direct.json().catch(() => null);
  assert(direct.status === 200, 'direct GET /content/calendar failed: ' + direct.status);
  assert(body && Array.isArray(body.items), 'unexpected calendar payload: ' + JSON.stringify(body).slice(0, 120));
  results.push('03 direct real GET /content/calendar returned 200 with ' + body.items.length + ' items');

  const apiOrigin = new URL(base).origin;
  const pageOrigin = location.origin;
  assert(apiOrigin !== pageOrigin, 'page and API origins unexpectedly identical');
  results.push('04 backend origin ' + apiOrigin + ' vs page origin ' + pageOrigin + ' (cross-origin=true)');

  return results;
}
