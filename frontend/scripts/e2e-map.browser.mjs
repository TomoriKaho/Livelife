// Real-backend map chain: no fetch replacement, no synthetic token.
// Preconditions: 127.0.0.1:8000 running with places catalogue registered and seed-activities.py
// seeded (activity e2e-activity-01 within the 3-day map window near 北京大学图书馆), CDP 9222 with
// geolocation permission + override, Vite 8765.
export async function verifyMapChain(activity) {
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
  const requests = () => performance.getEntriesByType('resource').map(entry => entry.name);
  const id = activity.ids['e2e-activity-01'];
  assert(id, 'missing seeded activity id');

  location.hash = '#/map';
  await wait(() => document.querySelector('#app .map-page'), 'the map page did not render');
  results.push('00 #/map rendered for a signed-out visitor (geolocation granted via CDP override)');

  // A denied state from an earlier visit can stick to the tracker; restart it once the CDP grant is active.
  const lt = await import('/src/platform/location-tracker.ts');
  if (lt.locationTrackingState.value !== 'located') {
    await lt.setLocationEnabled(false);
    await lt.setLocationEnabled(true);
    await wait(() => lt.locationTrackingState.value === 'located', 'location tracking did not become located', 15000);
  }

  const hit = await wait(() => requests().find(url => url.includes('/locations/activities')), 'no real request to /locations/activities was observed', 40000);
  results.push('01 page issued real GET ' + hit.split('?')[0] + ' (nearby query with a fresh location timestamp)');

  const card = await wait(() => Array.from(document.querySelectorAll('#app .event-card'))
    .find(node => node.textContent.includes('E2E-ACTIVITY')), 'the seeded nearby activity card did not appear', 30000);
  assert(card.textContent.includes('北京大学图书馆'), 'nearby card lacks the place name');
  results.push('02 附近活动 rendered the seeded activity card: ' + card.textContent.replace(/\s+/g, ' ').trim().slice(0, 60));

  const venues = document.querySelectorAll('#app .place-card').length;
  assert(venues > 0, '附近建筑 rendered no place card');
  results.push('03 附近建筑 rendered ' + venues + ' nearby building card(s) from the real catalogue');

  // direct API matches the page (fresh timestamp required by the query contract)
  const direct = await fetch(base + '/locations/activities?latitude=39.9905&longitude=116.3040&radius_m=500&limit=10&timestamp=' + Date.now(), { headers: { Accept: 'application/json' } });
  const payload = await json(direct);
  assert(direct.status === 200, 'direct GET /locations/activities failed: ' + direct.status);
  const item = (payload.items || []).find(entry => entry.id === id);
  assert(item && item.place && item.place.name === '北京大学图书馆', 'seeded activity missing from the direct API payload');
  results.push('04 direct GET /locations/activities returned the seeded activity at ' + item.place.name + ' (' + Math.round(item.distance_m) + ' m)');

  const apiOrigin = new URL(base).origin;
  assert(apiOrigin !== location.origin, 'page and API origins unexpectedly identical');
  results.push('05 backend origin ' + apiOrigin + ' vs page origin ' + location.origin + ' (cross-origin=true)');
  return results;
}
