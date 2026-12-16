// Real-backend content chain in an isolated Vite tab: no fetch replacement, no synthetic token.
// Preconditions: 127.0.0.1:8000 running, CDP 9222, Vite 8765, and the local dev database seeded with
//   backend/.venv/Scripts/python.exe tests/e2e/support/seed-content.py
// which ingests 24 synthetic records (platform e2e_seed, marker E2E-SEED) through the product's own
// InformationAggregator. The database is therefore no longer empty: an empty result is exercised with a
// keyword that matches no seeded record, and the card/pagination assertions depend on the 24 seed rows.
export async function verifyContentChain() {
  const auth = await import('/src/api/auth.ts');
  const { getApiBaseUrl } = await import('/src/platform/web.ts');
  const base = getApiBaseUrl().replace(/\/+$/, '');
  const baseOrigin = new URL(base).origin;
  const pageOrigin = location.origin;
  const results = [];
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const assert = (condition, message) => { if (!condition) throw new Error(message); };
  // Resource timing is read synchronously: a buffered PerformanceObserver delivers its batch in a
  // later task, so asserting right after a ready check that never awaited saw an empty list.
  const resourceUrls = () => performance.getEntriesByType('resource')
    .map(entry => entry.name)
    .filter(name => name.includes('/content/articles?'));
  async function wait(check, label, timeout = 25000) {
    const until = Date.now() + timeout;
    while (Date.now() < until) { const value = check(); if (value) return value; await sleep(50); }
    throw new Error(label);
  }
  const section = () => document.querySelector('#app .interests-page section[aria-label="公开内容列表"]');
  const statusText = () => {
    const node = section() ? section().querySelector('p[role="status"]') : null;
    return node ? node.textContent.trim() : '';
  };
  const settled = () => (statusText().includes('已显示') ? statusText() : null);
  const shown = () => {
    const match = statusText().match(/已显示\s*(\d+)\s*条/);
    return match ? Number(match[1]) : null;
  };
  const cards = () => Array.from(section() ? section().querySelectorAll('.feed-card') : []);
  const button = label => Array.from(section() ? section().querySelectorAll('button') : [])
    .find(node => node.textContent.trim() === label) || null;
  const listText = () => (section() ? section().textContent : '') || '';
  // Search through the real filter form so the page, not the script, builds the request.
  async function submitKeyword(value) {
    const input = await wait(() => document.querySelector('#app .interests-page input[type="search"]'), 'keyword input missing');
    const before = resourceUrls().length;
    input.value = value;
    input.dispatchEvent(new Event('input', { bubbles: true }));
    await sleep(400);
    const form = document.querySelector('#app .interests-page form.filters');
    assert(form, 'filter form missing');
    form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    await wait(() => resourceUrls().length > before, 'keyword search fired no real request: ' + value);
    const urls = resourceUrls();
    const url = urls[urls.length - 1];
    assert(new URL(url).searchParams.get('keyword') === value, 'keyword was not forwarded: ' + url);
    return url;
  }
  auth.clearSession();
  try {
    location.hash = '#/interests';
    await wait(() => document.querySelector('#app .interests-page'), 'interests page did not render');
    const title = document.querySelector('#app .interests-page #page-title');
    assert(title && title.textContent.includes('兴趣广场'), 'interests heading missing');
    assert(auth.readAuthToken() === null, 'content chain unexpectedly held a session');
    results.push('00 /interests rendered for a signed-out visitor with no token');

    const status = await wait(settled, 'public list never settled');
    assert(cards().length === 20, 'the first page did not render the default 20 cards: ' + cards().length);
    assert(shown() === 20, 'status disagrees with the rendered cards: ' + status);
    const loaded = resourceUrls();
    assert(loaded.length > 0, 'no real /content/articles request was observed');
    const firstUrl = loaded[loaded.length - 1];
    assert(new URL(firstUrl).origin === baseOrigin, 'content request did not target the configured backend: ' + firstUrl);
    results.push('01 real GET ' + firstUrl + ' finished; the seeded list rendered 20 cards and reported ' + status);

    const fields = cards().map(card => ({
      source: card.querySelector('p.source') ? card.querySelector('p.source').textContent.trim() : '',
      title: card.querySelector('h3') ? card.querySelector('h3').textContent.trim() : '',
      excerpt: card.querySelector('p.excerpt') ? card.querySelector('p.excerpt').textContent.trim() : '',
      link: card.querySelector('a') ? card.querySelector('a').getAttribute('href') || '' : '',
    }));
    assert(fields.every(item => item.title && item.source && item.excerpt), 'a rendered card is missing its title, source or excerpt');
    assert(fields.some(item => item.title.includes('E2E 样本文章')), 'seeded titles are not rendered');
    assert(fields.some(item => item.excerpt.includes('E2E-SEED')), 'seeded excerpt text is not rendered');
    assert(fields.some(item => item.source.includes('e2e_seed')), 'the platform label is not rendered');
    assert(fields.some(item => item.link.startsWith('https://example.invalid/e2e/')), 'seeded outbound links are not rendered');
    results.push('02 the first page rendered title, source, excerpt and outbound link from the seeded records');

    const more = button('加载更多');
    assert(more, 'the pagination control is missing while more rows exist');
    more.click();
    await wait(() => shown() !== null && cards().length === shown() && cards().length > 20, 'loading more did not extend the list');
    const afterMore = cards().length;
    assert(afterMore >= 24, 'the seeded database should extend to at least 24 cards, got ' + afterMore);
    assert(!button('加载更多'), 'the pagination control survived the last page');
    results.push('03 加载更多 extended the list from 20 to ' + afterMore + ' cards and then disappeared');

    const everyPage = listText();
    for (const label of ['未提供标题', '来源名称缺失', '暂无原文链接', '发布时间未知']) {
      assert(everyPage.includes(label), 'the fallback label is missing after loading every page: ' + label);
    }
    results.push('04 records without a title, source, link or publish time rendered their fallback labels');

    const emptyUrl = await submitKeyword('e2e-empty-probe');
    const emptyStatus = await wait(settled, 'keyword search never settled');
    assert(shown() === 0, 'a keyword matching no seeded record still returned rows: ' + emptyStatus);
    assert(cards().length === 0, 'an empty result still rendered cards');
    assert(listText().includes('暂无符合条件的内容'), 'empty-state hint missing');
    assert(!(section() ? section().querySelector('[role="alert"]') : null), 'an empty result raised an error state instead of the empty state');
    results.push('05 ' + emptyUrl + ' matched nothing and the list settled on ' + emptyStatus + ' with the empty-state hint');

    const seedUrl = await submitKeyword('E2E-SEED');
    const seedStatus = await wait(settled, 'seeded keyword search never settled');
    assert(cards().length === 20, 'the seeded keyword did not return a full first page: ' + seedStatus);
    assert(shown() === cards().length, 'the seeded keyword count disagrees with the rendered cards: ' + seedStatus);
    assert(cards().every(card => card.textContent.includes('E2E-SEED')), 'a card in the keyword result does not carry the seeded marker');
    results.push('06 ' + seedUrl + ' filtered the list to the seeded records and settled on ' + seedStatus);

    const direct = await fetch(base + '/content/articles?offset=0&limit=20', { headers: { Accept: 'application/json' } });
    const payload = await direct.json().catch(() => null);
    assert(direct.status === 200, 'direct /content/articles returned ' + direct.status);
    assert(payload && Array.isArray(payload.items), 'direct /content/articles has no items array');
    assert(payload.items.length === 20, 'direct /content/articles returned ' + payload.items.length + ' items');
    assert(payload.next_offset === 20, 'direct /content/articles reported next_offset=' + payload.next_offset);
    results.push('07 direct real GET /content/articles returned 200 with 20 items and next_offset=20');

    results.push('08 backend origin ' + baseOrigin + ' vs page origin ' + pageOrigin + ' (cross-origin=' + String(baseOrigin !== pageOrigin) + ')');
    return results;
  } finally {
    location.hash = '#/calendar';
    await sleep(100);
    auth.clearSession();
  }
}
