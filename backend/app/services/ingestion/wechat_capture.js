async page => {
    const url = new URL(page.url());
    if (url.origin !== 'https://mp.weixin.qq.com' || url.username || url.password) {
        throw new Error('Open a public WeChat article first.');
    }
    const short = /^\/s\/([A-Za-z0-9_-]+)$/.exec(url.pathname);
    let identity;
    if (short) {
        identity = short[1];
        url.search = '';
    } else if (url.pathname === '/s') {
        const keys = ['__biz', 'mid', 'idx', 'sn'];
        const values = Object.fromEntries(keys.map(key => [key, url.searchParams.get(key)]));
        if (keys.some(key => url.searchParams.getAll(key).length > 1)
            || !/^[A-Za-z0-9+/=_-]{1,128}$/.test(values.__biz ?? '')
            || !/^[1-9][0-9]{0,19}$/.test(values.mid ?? '')
            || !/^[1-9][0-9]{0,5}$/.test(values.idx ?? '')
            || (values.sn !== null && !/^[a-fA-F0-9]{32}$/.test(values.sn))) {
            throw new Error('Invalid or ambiguous article identity.');
        }
        identity = `${values.__biz}:${values.mid}:${values.idx}`;
        url.search = '';
        for (const key of keys) if (values[key] !== null) url.searchParams.set(key, values[key]);
    } else {
        throw new Error('Login and verification pages are not articles.');
    }
    url.hash = '';
    const captureUrl = url.href;

    const { title, publisher, content, publication, publicIdentity } = await page.evaluate(() => {
        const text = selector => document.querySelector(selector)?.innerText.trim();
        return {
            title: text('#activity-name'),
            publisher: text('#js_name'),
            content: text('#js_content'),
            publication: text('#publish_time'),
            publicIdentity: { biz: window.biz, mid: window.mid, idx: window.idx, sn: window.sn },
        };
    });
    if (!title || !publisher || !content) {
        throw new Error('The article text is unavailable in this tab.');
    }

    // Use the article's own public identity to keep short-link captures compatible
    // with existing biz:mid:idx records. Never read cookies or session storage.
    if (/^[A-Za-z0-9+/=_-]{1,128}$/.test(publicIdentity.biz ?? '')
        && /^[1-9][0-9]{0,19}$/.test(publicIdentity.mid ?? '')
        && /^[1-9][0-9]{0,5}$/.test(publicIdentity.idx ?? '')) {
        const publishedIdentity = `${publicIdentity.biz}:${publicIdentity.mid}:${publicIdentity.idx}`;
        if (!short && identity !== publishedIdentity) {
            throw new Error('Article metadata does not match its URL.');
        }
        identity = publishedIdentity;
        url.pathname = '/s';
        url.search = '';
        url.searchParams.set('__biz', publicIdentity.biz);
        url.searchParams.set('mid', publicIdentity.mid);
        url.searchParams.set('idx', publicIdentity.idx);
        if (/^[a-fA-F0-9]{32}$/.test(publicIdentity.sn ?? '')) {
            url.searchParams.set('sn', publicIdentity.sn);
        }
    }

    const timestamp = /^(\d{4})年(\d{1,2})月(\d{1,2})日\s+(\d{1,2}):(\d{2})$/.exec(
        publication ?? '',
    );
    let publishedAt = null;
    if (timestamp) {
        const [, year, month, day, hour, minute] = timestamp;
        const pad = value => value.padStart(2, '0');
        publishedAt = `${year}-${pad(month)}-${pad(day)}T${pad(hour)}:${minute}:00+08:00`;
    }
    return {
        platform: 'wechat',
        source_id: identity,
        source_url: url.href,
        source_name: publisher,
        title,
        content,
        fetched_at: new Date().toISOString(),
        published_at: publishedAt,
        raw_payload: { published_text: publication ?? null, capture_url: captureUrl },
    };
}
