// Run in an isolated Vite development tab after the calendar page has mounted:
// await (await import('/scripts/agent-conversation.browser.mjs')).verifyAgentConversation()
import router from '../src/router/index.ts';
import { authState, writeAuthToken, clearSession } from '../src/api/auth.ts';

export async function verifyAgentConversation() {
  const originalFetch = window.fetch, originalRoute = router.currentRoute.value.fullPath;
  const storageKey = 'livelife.agent.session.v3', savedSession = sessionStorage.getItem(storageKey);
  const savedLocal = localStorage.getItem('livelife.auth.token'), savedTab = sessionStorage.getItem('livelife.auth.token'), savedUser = authState.user;
  const requests = [], results = [], encoder = new TextEncoder();
  const assert = (condition, message) => { if (!condition) throw new Error(message); results.push(message); };
  const waitFor = async (condition, message) => {
    const deadline = performance.now() + 5000;
    while (!condition()) {
      if (performance.now() > deadline) throw new Error(message);
      await new Promise(resolve => requestAnimationFrame(resolve));
    }
  };
  const quota = () => document.querySelector('#lili-history .agent-quota');
  const openHistory = async () => {
    document.querySelector('.history-button').click();
    await waitFor(() => quota(), 'Quota was missing from the history drawer');
  };
  const closeHistory = async () => {
    document.querySelector('#lili-history .drawer-close').click();
    await waitFor(() => !quota(), 'History drawer did not close');
  };
  const resetAt = new Date(Date.now() + 60_000).toISOString();
  let balance = 1000, reserved = 0, quotaReads = 0;
  let failQuota = false, holdQuota = false, releaseQuota;
  let olderReply;
  const session = { session_id: crypto.randomUUID(), session_token: 'browser-test-only', expires_at: new Date(Date.now() + 86400000).toISOString() };
  const bubbles = () => document.querySelectorAll('#app .message-agent .message-bubble');
  const users = () => document.querySelectorAll('#app .message-user');
  const editor = () => document.querySelector('#app textarea');
  const sendButton = () => document.querySelector('#app .send-button');
  const conversation = () => document.querySelector('#app .conversation');
  const conversationContent = () => conversation()?.querySelector('.elastic-list-content');
  const position = () => {
    const viewport = conversation().getBoundingClientRect(), content = conversationContent().getBoundingClientRect();
    return { top: content.top - viewport.top, atTop: Math.abs(content.top - viewport.top) < 3, atBottom: Math.abs(content.bottom - viewport.bottom) < 3 };
  };
  const paint = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  const mouse = (target, type, x, y) => target.dispatchEvent(new MouseEvent(type, {
    bubbles: true, cancelable: true, button: 0, buttons: type === 'mouseup' ? 0 : 1, clientX: x, clientY: y,
  }));
  const input = async text => {
    editor().value = text; editor().dispatchEvent(new Event('input', { bubbles: true }));
    await waitFor(() => !sendButton().disabled, 'Send button did not become ready');
  };
  const emit = (index, event, data) => requests[index].controller.enqueue(
    encoder.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`),
  );
  const complete = index => { emit(index, 'done', { status: 'completed' }); requests[index].controller.close(); };
  try {
    await router.push('/calendar');
    window.fetch = async (url, init) => {
      const path = new URL(url instanceof Request ? url.url : String(url), location.href).pathname;
      if (path.endsWith('/agent/quota')) {
        quotaReads++;
        const response = Response.json({ limit: 1000, used: 1000 - balance - reserved, reserved,
          remaining: balance, reset_at: resetAt });
        if (failQuota) throw new TypeError('offline');
        if (holdQuota) return new Promise(resolve => { releaseQuota = () => resolve(response); });
        return response;
      }
      if (path.endsWith('/auth/me')) return Response.json({ id: 'browser-user', email: 'browser@stu.pku.edu.cn' });
      if (path.endsWith('/notifications/sync')) {
        return Response.json({ owner: 'browser-user', items: [], limited: false, as_of: new Date().toISOString(), remote_push_available: false });
      }
      if (path.endsWith('/agent/sessions')) return init?.method === 'POST' ? Response.json(session, {status:201}) : Response.json({items:[],next_offset:null});
      if (path.endsWith(`/agent/sessions/${session.session_id}`)) {
        const older = new URL(url, location.href).searchParams.has('before');
        return Response.json({ ...session, messages: older && olderReply ? [olderReply] : [], next_before: olderReply && !older ? 2 : null });
      }
      if (path.includes('/content/activities/')) return Response.json({ detail: 'Activity unavailable' }, { status: 404 });
      if (path.endsWith('/messages/stream')) {
        const request = { body: JSON.parse(init.body), controller: null };
        requests.push(request);
        return new Response(new ReadableStream({
          start(controller) { request.controller = controller; },
        }), { headers: { 'Content-Type': 'text/event-stream' } });
      }
      return originalFetch(url, init);
    };
    writeAuthToken('browser-account-test-only');
    await router.push('/agent');
    await waitFor(() => editor() && !document.querySelector('#app .conversation-date')?.textContent.includes('正在连接'), 'Conversation did not load');
    assert(!document.querySelector('.agent-quota') && quotaReads === 0, 'closed history keeps quota off the chat page');
    await openHistory();
    await waitFor(() => quota()?.firstElementChild.textContent === '今日剩余额度 100%', 'Initial account quota did not load');
    const rows = quota().children;
    assert(rows.length === 2 && rows[1].textContent.startsWith('下次刷新') &&
      rows[1].querySelector('time')?.dateTime === resetAt && !quota().querySelector('button,details,summary'),
      'history quota shows only the remaining percentage and reset time');
    balance = 0;
    await closeHistory();
    await openHistory();
    await waitFor(() => quota().firstElementChild.textContent === '今日剩余额度 0%', 'Exhausted quota did not show zero percent');
    await closeHistory();
    failQuota = true;
    await openHistory();
    await waitFor(() => quota().textContent.includes('暂时无法读取'), 'Read failure did not clear quota');
    assert(!quota().textContent.includes('%') && !quota().querySelector('time'), 'failed refresh hides outdated balance');
    failQuota = false;
    balance = 1000;
    window.dispatchEvent(new Event('online'));
    await waitFor(() => quota().textContent.includes('100%'), 'Reconnect did not restore quota');
    await closeHistory();
    await input('按钮发送的问题'); sendButton().click();
    await waitFor(() => requests.length === 1 && users().length === 1, 'Click did not append a user message');
    assert(editor().value === '', 'click clears draft and appends exactly one user message');
    assert(requests[0].body.content === '按钮发送的问题', 'click sends the entered question');
    assert(sendButton().disabled, 'duplicate send is disabled while streaming');
    await openHistory();
    balance = 935; reserved = 65;
    const firstMessageId = crypto.randomUUID();
    emit(0, 'message_start', { message_id: firstMessageId });
    await waitFor(() => quota().textContent.includes('93.5%'), 'In-flight reservation did not load');
    emit(0, 'delta', { text: '第一段' });
    await waitFor(() => bubbles()[0]?.textContent === '第一段', 'First delta was not rendered before completion');
    const excerpt = '公开片段'.repeat(100) + '\n\nOBJ 文件 🎬';
    const importedExcerpt = '\uFFFC\n  \uFFFC\uFFFC  \r\n' + excerpt.replace('OBJ 文件', 'OBJ\uFFFC文件') + '\n\uFFFC';
    emit(0, 'citation', { information_id: crypto.randomUUID(), rank: 1, title: '测试来源', platform: 'test', published_at: '2026-12-06T09:00:00+08:00', snippet: importedExcerpt, source_url: 'https://example.test/source' });
    await waitFor(() => document.querySelector('#app .citation-link'), 'Citation was not rendered during streaming');
    const card = document.querySelector('#app .citation-card');
    assert(!card.querySelector('.citation-meta time') && !card.querySelector('.citation-meta').textContent.includes('2026'), 'source header omits the publication date');
    const details = card.querySelector('details');
    assert(card.querySelector('.citation-number').textContent === '来源 1' && !details.open, 'numbered source starts collapsed');
    details.querySelector('summary').click();
    assert(details.open && card.querySelector('.citation-snippet').textContent === excerpt, 'excerpt omits object placeholders and preserves paragraphs, literal OBJ and emoji');
    details.querySelector('summary').click();
    assert(!details.open && card.querySelector('.citation-link').href === 'https://example.test/source', 'source closes and retains its original link');
    const event = { rank: 2, resource_type: 'activity', information_id: crypto.randomUUID(),
      title: '讲座', platform: 'test', snippet: '回答时的证据', source_url: null };
    const citations = [event,
      { ...event, rank: 3, resource_type: 'article', map_building_id: 'r3249649', source_url: 'javascript:alert(1)' },
      { ...event, rank: 4, information_id: 'broken-id', map_building_id: 'r3249649' },
      { ...event, rank: 5, map_building_id: 'unmapped' },
      { ...event, rank: 6, map_building_id: 'r3249649' }];
    for (const citation of citations) emit(0, 'citation', citation);
    const cards = () => [...document.querySelectorAll('.message-agent .citation-card')];
    await waitFor(() => cards().length === 6, 'Missing citation cards');
    const actions = cards().map(card => [...card.querySelectorAll('a')].map(link => link.dataset.action || 'source').join(','));
    assert(actions.join('|') === 'source|detail|||detail|detail,map',
      'old records, articles, unsafe URLs, invalid IDs and unmapped places expose only verified links');
    emit(0, 'delta', { text: '第二段[S1]，格式示例 `[S1]`' });
    await waitFor(() => bubbles()[0]?.textContent === '第一段第二段〔来源 1〕，格式示例 `[S1]`', 'Inline reference did not match its source card');
    results.push('text and citations update incrementally before done');
    balance = 958; reserved = 0;
    emit(0, 'usage', { input_tokens: 30, output_tokens: 12, estimated: false });
    complete(0);
    await waitFor(() => quota().textContent.includes('95.8%'), 'Settled quota did not refresh');
    assert(!/模型返回|系统估算|本轮用量未提供|输入 30 \/ 输出 12/.test(document.querySelector('.message-agent').textContent), 'completed replies omit per-message token counts');
    await waitFor(() => document.querySelector('#app .rating-action'), 'Completion did not enable feedback');
    assert(!document.querySelector('#app .thinking-message'), 'completion removes the thinking indicator without further input');

    await closeHistory();
    await input('快捷键发送的问题');
    editor().dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', ctrlKey: true, bubbles: true }));
    await waitFor(() => requests.length === 2 && users().length === 2, 'Keyboard send did not append a user message');
    assert(editor().value === '' && requests[1].body.content === '快捷键发送的问题', 'Ctrl+Enter clears draft and sends exactly one question');
    emit(1, 'delta', { text: '半截回答' });
    requests[1].controller.close();
    await waitFor(() => [...document.querySelectorAll('#app .message-actions button')].some(button => button.textContent.includes('重试')), 'EOF without done did not expose retry');
    assert(bubbles()[1]?.textContent.includes('半截回答') && bubbles()[1]?.textContent.includes('未完整生成'), 'partial EOF retains partial text with explicit incomplete notice');
    assert(document.querySelectorAll('#app .rating-action').length === 2, 'incomplete reply does not expose feedback actions');
    const retry = [...document.querySelectorAll('#app .message-actions button')].find(button => button.textContent.includes('重试'));
    retry.click();
    await waitFor(() => requests.length === 3, 'Retry did not send a request');
    assert(
      users().length === 2
      && requests[2].body.content === '快捷键发送的问题'
      && requests[2].body.client_request_id === requests[1].body.client_request_id,
      'retry reuses the logical client_request_id without duplicating the user message',
    );
    emit(2, 'delta', { text: '重试成功' }); complete(2);
    await waitFor(() => bubbles().length === 2 && bubbles()[1]?.textContent === '重试成功', 'Retry response did not update the bubble in place');

    await input('滚动定位测试 '.repeat(180)); sendButton().click();
    await waitFor(() => requests.length === 4 && users().length === 3, 'Long message did not send');
    await waitFor(() => position().atBottom, 'Sending a message did not scroll to the conversation bottom');
    conversation().focus(); conversation().dispatchEvent(new KeyboardEvent('keydown', { key: 'Home', bubbles: true }));
    await waitFor(() => position().atTop, 'Home did not move the conversation away from the bottom');
    emit(3, 'delta', { text: '用户正在阅读历史时不应跳回底部。'.repeat(80) });
    await waitFor(() => bubbles()[2]?.textContent.includes('不应跳回底部'), 'Long streaming delta did not render');
    assert(position().atTop, 'streaming preserves a reader who has scrolled up');
    conversation().dispatchEvent(new KeyboardEvent('keydown', { key: 'End', bubbles: true }));
    await waitFor(() => position().atBottom, 'End did not move the conversation to the bottom');
    emit(3, 'delta', { text: '继续跟随底部。'.repeat(40) });
    await waitFor(() => bubbles()[2]?.textContent.includes('继续跟随底部'), 'Second streaming delta did not render');
    await waitFor(() => position().atBottom, 'Streaming content did not keep a bottom reader at the bottom');
    await paint();
    const viewport = conversation().getBoundingClientRect(), x = viewport.left + viewport.width / 2;
    try {
      mouse(conversation(), 'mousedown', x, viewport.top + 40);
      mouse(window, 'mousemove', x, viewport.top + 100);
      mouse(window, 'mousemove', x, viewport.top + 160);
      await paint();
      const readingTop = position().top;
      assert(!position().atBottom, 'drag leaves the bottom before release');
      emit(3, 'delta', { text: '拖动未松手时收到的内容。'.repeat(40) });
      await waitFor(() => bubbles()[2]?.textContent.includes('拖动未松手'), 'Delta during dragging did not render');
      await paint();
      assert(Math.abs(position().top - readingTop) < 3, 'streaming preserves the reading position during an active drag');
    } finally {
      mouse(window, 'mouseup', x, viewport.top + 160);
    }
    complete(3);
    await waitFor(() => !document.querySelector('#app .thinking-message'), 'Dragged response did not complete');
    conversation().focus({ preventScroll: true });
    conversation().dispatchEvent(new KeyboardEvent('keydown', { key: 'Home', bubbles: true }));
    await waitFor(() => position().atTop, 'Home after dragging did not reach history');
    await input('阅读历史后主动发送'); sendButton().click();
    await waitFor(() => requests.length === 5 && users().length === 4, 'Send while reading history did not append a user message');
    await waitFor(() => position().atBottom, 'Sending while reading history did not force the bottom');
    complete(4);
    results.push('sending forces the bottom while streaming respects manual reading position');
    olderReply = { id: firstMessageId, role: 'assistant', content: '第一段第二段', status: 'completed', citations: [event] };
    await input('返回后继续提问');
    cards()[1].querySelector('[data-action="detail"]').click();
    await waitFor(() => router.currentRoute.value.path === '/detail', 'Activity detail did not open');
    assert(router.currentRoute.value.query.id === event.information_id, 'detail route keeps the citation UUID');
    router.back();
    await waitFor(() => document.activeElement?.dataset.action === 'detail' && editor()?.value === '返回后继续提问',
      'Back did not restore the older citation and draft');
    assert(cards().length === 1 && cards()[0].textContent.includes('回答时的证据'), 'back restores the selected older message from server history');
    await openHistory();
    await waitFor(() => quota()?.textContent.includes('95.8%'), 'Reopened history did not refresh the balance');
    await closeHistory();
    holdQuota = true;
    const previousReads = quotaReads;
    await openHistory();
    await waitFor(() => quotaReads > previousReads && releaseQuota, 'Delayed quota request did not start');
    writeAuthToken('browser-account-next');
    releaseQuota();
    await waitFor(() => !quota(), 'Account switch did not clear Agent page');
    holdQuota = false; balance = 999; reserved = 0;
    await router.push('/agent');
    await openHistory();
    await waitFor(() => quota()?.textContent.includes('99.9%'), 'New account did not load its own quota');
    assert(!quota().textContent.includes('95.8%'), 'previous account quota is absent after switch');
    return results;
  } finally {
    await router.push('/calendar');
    for (const request of requests) request.controller.error(new DOMException('Test finished', 'AbortError'));
    window.fetch = originalFetch;
    clearSession();
    if (savedLocal !== null) localStorage.setItem('livelife.auth.token', savedLocal);
    if (savedTab !== null) sessionStorage.setItem('livelife.auth.token', savedTab);
    authState.user = savedUser;
    if (savedSession === null) sessionStorage.removeItem(storageKey);
    else sessionStorage.setItem(storageKey, savedSession);
    await router.push(originalRoute);
  }
}
