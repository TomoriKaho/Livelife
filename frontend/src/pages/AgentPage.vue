<script>
import { createBrowseContext } from './map/browse-context';
import { onAuthSessionChange } from '../api/auth';

const citationReturn = createBrowseContext();
onAuthSessionChange(citationReturn.clear);
export const pageMeta = {
  key: 'agent', id: 'D-06', title: 'LiLi 智能助手', placeholder: 'Agent 对话页',
  label: 'AGENT', eyebrow: '', icon: 'agent', accent: 'lavender', nav: 'agent',
  back: false, immersive: true, customHeading: true,
};
</script>

<script setup>
import { useRouter } from 'vue-router';
import { authState, restoreSession } from '../api/auth';
import { registerBackHandler } from '../platform/android-navigation';
import { sessionShuffle } from '../data/session-style';
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue';
import { loadAgentSession, rateAgentMessage, sendAgentMessage, listAgentSessions, createAgentSession, closeAgentSession, loadAgentMessages, selectAgentSession, selectAgentDraft, pinAgentSession } from '../api/agent';
import AgentIcon from './agent/AgentIcon.vue';
import AgentCitationCard from './agent/AgentCitationCard.vue';
import AgentQuota from './agent/AgentQuota.vue';
import LiLiAvatar from './agent/LiLiAvatar.vue';
import UserPlaneAvatar from './agent/UserPlaneAvatar.vue';
import ElasticList from './agent/ElasticList.vue';
import ElasticTextarea from './agent/ElasticTextarea.vue';
import { composerPlacement } from './agent/composer-layout.mjs';
import { canRetryMessage, failureNoticeText, isTransientBusyError, messageStatusNote } from './agent/message-state';

const router = useRouter();
const colors = sessionShuffle('agent-demo-colors', ['mint', 'blue', 'pink', 'lavender', 'yellow']);
const messages = ref([]), session = ref(null), loading = ref(true), sending = ref(false);
const history = ref([]), historyQuery = ref(''), historyOffset = ref(null), historyLoading = ref(false), historyError = ref('');
const temporaryExists = ref(false), temporaryText = ref(''), menuItem = ref(null), menuStyle = ref({}), menuBusy = ref(false);
const nextBefore = ref(null), conversationError = ref(''), wantedSessionId = ref(null);
let selectionGeneration = 0, historyGeneration = 0;
const historyOpen = ref(false), drawer = ref(null), historyTrigger = ref(null), mounted = ref(false);
const composer = ref(null), draft = ref(''), notice = ref('');
const ready = computed(() => authState.phase === 'ready' && !conversationError.value && Boolean(draft.value.trim()) && !sending.value && !loading.value);
const conversation = ref(null), quotaPanel = ref(null);
const composerPanel = ref(null), expanded = ref(false), longDraft = ref(false);
const panelBottom = ref(86), panelTop = ref(0), panelInset = ref(17), reservedHeight = ref(140);
let layoutObserver, layoutFrame, conversationScrollFrame, restingViewportHeight = 0, inputFocused = false, keyboardWasOpen = false, compactPanelHeight = 140, followingConversation = true;
function viewportHeight() { return window.visualViewport?.height || window.innerHeight; }
function updateLayout() {
  const shell = document.querySelector('.phone-shell'), nav = shell?.querySelector('.bottom-nav');
  if (!shell || !composerPanel.value) return;
  const rect = shell.getBoundingClientRect(), view = window.visualViewport;
  if (!inputFocused && !keyboardWasOpen) restingViewportHeight = viewportHeight();
  const navHeight = nav?.getBoundingClientRect().height || 0;
  const placement = composerPlacement({
    shellTop: rect.top, shellBottom: rect.bottom, navigationHeight: navHeight,
    viewportTop: view?.offsetTop || 0, viewportHeight: viewportHeight(),
    restingHeight: restingViewportHeight, focused: inputFocused, scale: view?.scale || 1, keyboardWasOpen,
  });
  keyboardWasOpen = placement.keyboardOpen;
  panelBottom.value = placement.bottom; panelTop.value = placement.top;
  panelInset.value = rect.width < 360 ? 10 : 17;
  if (!expanded.value) compactPanelHeight = composerPanel.value.getBoundingClientRect().height;
  reservedHeight.value = compactPanelHeight + Math.max(0, placement.bottom - navHeight);
}
function queueLayout() { cancelAnimationFrame(layoutFrame); layoutFrame = requestAnimationFrame(updateLayout); }
function focusInput() {
  if (!inputFocused && !keyboardWasOpen) restingViewportHeight = viewportHeight();
  inputFocused = true; queueLayout();
}
function blurInput() { inputFocused = false; queueLayout(); }
function toggleExpanded() {
  expanded.value = !expanded.value;
  // Focus synchronously inside the tap, so iOS retains its open keyboard.
  composer.value?.focus(); nextTick(queueLayout);
}
let noticeTimer, previousFocus, inerted = [], activeRequestController = null;
function notify(text) { clearTimeout(noticeTimer); notice.value = text; noticeTimer = setTimeout(() => { notice.value = ''; }, 2400); }
function displayMessageText(message) {
  if (message.role !== 'agent' || !message.citations.length) return message.text;
  let delimiter = '';
  return message.text.replace(/`+|~{3,}|\[S(\d+)\]/g, (token, rank) => {
    if (!rank) {
      if (!delimiter) delimiter = token;
      else if (delimiter === token) delimiter = '';
      return token;
    }
    return !delimiter && message.citations.some(citation => String(citation.rank) === rank) ? `〔来源 ${rank}〕` : token;
  });
}
const segments = text => text.split(/(\*\*[^*]+\*\*)/g).map(value => ({ text: value.startsWith('**') ? value.slice(2, -2) : value, bold: value.startsWith('**') }));
function updateConversationFollowing(atBottom) { followingConversation = atBottom; }
function queueConversationBottom(force = false) {
  if (force) followingConversation = true;
  if (!followingConversation) return;
  cancelAnimationFrame(conversationScrollFrame);
  conversationScrollFrame = requestAnimationFrame(async () => {
    conversationScrollFrame = undefined;
    await nextTick();
    if (mounted.value && followingConversation) conversation.value?.scrollToBottom(0);
  });
}
function updateAssistantMessage(update) {
  const shouldFollow = followingConversation;
  update();
  if (shouldFollow) queueConversationBottom();
}
function viewMessage(message, index) {
  return {
    id: message.id,
    role: message.role === 'assistant' ? 'agent' : 'user',
    text: message.content,
    status: message.status,
    errorCode: message.error_code || null,
    citations: message.citations || [],
    rating: message.rating || null,
    color: colors[index % colors.length],
    clientRequestId: message.client_request_id || null,
    requestId: message.request_id || null,
  };
}
let returnTarget = citationReturn.take(window.history.state?.position);
function rememberCitation(event, message, citation) {
  if (!session.value || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  citationReturn.save(window.history.state?.position, {
    sessionId: session.value.session_id, messageId: message.id, rank: citation.rank,
    action: event.currentTarget.dataset.action, draft: draft.value, revision: authState.revision,
  });
}
async function loadConversation(id) {
  if (returnTarget?.revision !== authState.revision || returnTarget?.sessionId !== id) returnTarget = null;
  wantedSessionId.value = id || null; conversationError.value = '';
  const generation = ++selectionGeneration;
  activeRequestController?.abort(); sending.value = false;
  messages.value = []; session.value = null; nextBefore.value = null; draft.value = '';
  const revision = authState.revision;
  loading.value = true;
  try {
    const result = await loadAgentSession(id);
    if (!mounted.value || revision !== authState.revision || generation !== selectionGeneration) return;
    if (result.session) selectAgentSession(result.session);
    else { temporaryExists.value = true; selectAgentDraft(); }
    session.value = result.session;
    messages.value = result.messages.map(viewMessage);
    nextBefore.value = result.next_before;
    const target = returnTarget;
    if (target && result.session?.session_id === target.sessionId) {
      // Older citations can be outside the most recent page after returning.
      while (!messages.value.some(message => message.id === target.messageId) && nextBefore.value) {
        const before = nextBefore.value;
        const page = await loadAgentMessages(id, before);
        if (generation !== selectionGeneration || revision !== authState.revision) return;
        messages.value = [...page.messages.map(viewMessage), ...messages.value];
        nextBefore.value = page.next_before;
        if (nextBefore.value >= before) break;
      }
      draft.value = target.draft;
      loading.value = false;
      await nextTick();
      if (generation !== selectionGeneration) return;
      const card = document.getElementById(`citation-${target.messageId}-${target.rank}`);
      const link = card?.querySelector(`[data-action="${target.action}"]`);
      conversation.value?.refresh();
      link?.focus({ preventScroll: true });
      if (!link) conversation.value?.scrollToBottom(0);
      returnTarget = null;
    } else {
      await nextTick(); conversation.value?.scrollToBottom();
    }
  } catch (error) {
    if (revision !== authState.revision || generation !== selectionGeneration) return;
    if (error.message === 'authentication_required') { router.replace('/onboarding'); return; }
    conversationError.value = '对话加载失败，请检查连接后重试。';
    notify(conversationError.value);
  } finally { if (generation === selectionGeneration) loading.value = false; }
}
async function copy(message) {
  const text = displayMessageText(message).replace(/\*\*/g, '');
  try {
    if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(text);
    else {
      const selection = document.activeElement, area = document.createElement('textarea');
      area.value = text; area.style.cssText = 'position:fixed;opacity:0;pointer-events:none'; document.body.append(area); area.select();
      try { if (!document.execCommand('copy')) throw new Error('COPY_FAILED'); } finally { area.remove(); selection?.focus({ preventScroll: true }); }
    }
    notify('已复制这条消息');
  } catch { notify('复制失败，请长按消息复制'); }
}
async function send(retryTarget = null) {
  if (authState.phase !== 'ready' || sending.value || loading.value || conversationError.value) return;
  const isRetry = Boolean(retryTarget?.userMessage && retryTarget?.assistantMessage);
  const text = (isRetry ? retryTarget.userMessage.text : draft.value).trim();
  if (!text) return;
  let userMessage = isRetry ? retryTarget.userMessage : null;
  if (!userMessage) {
    userMessage = reactive({
      id: crypto.randomUUID(),
      role: 'user',
      text,
      status: 'completed',
      errorCode: null,
      citations: [],
      rating: null,
      color: colors[messages.value.length % colors.length],
      clientRequestId: crypto.randomUUID(),
      requestId: null,
    });
    messages.value.push(userMessage);
    draft.value = '';
  } else if (!userMessage.clientRequestId) {
    userMessage.clientRequestId = crypto.randomUUID();
  }
  const previousSnapshot = isRetry ? {
    text: retryTarget.assistantMessage.text,
    citations: [...retryTarget.assistantMessage.citations],
    status: retryTarget.assistantMessage.status,
    errorCode: retryTarget.assistantMessage.errorCode || null,
    resetAt: retryTarget.assistantMessage.resetAt,
  } : null;
  const assistant = isRetry ? retryTarget.assistantMessage : reactive({
    id: crypto.randomUUID(),
    role: 'agent',
    text: '',
    status: 'pending',
    errorCode: null,
    citations: [],
    rating: null,
    color: colors[messages.value.length % colors.length],
    clientRequestId: null,
    requestId: null,
  });
  if (isRetry) {
    assistant.text = '';
    assistant.citations = [];
    assistant.status = 'pending';
    assistant.errorCode = null;
    assistant.resetAt = undefined;
    assistant.rating = null;
  } else {
    messages.value.push(assistant);
  }
  sending.value = true;
  let streamStarted = false;
  let terminalStatus = null;
  if (!isRetry || messages.value.at(-1) === assistant) queueConversationBottom(true);
  const generation = selectionGeneration, revision = authState.revision;
  const controller = new AbortController();
  activeRequestController = controller;
  try {
    if (!session.value) {
      const created = await createAgentSession();
      if (!mounted.value || generation !== selectionGeneration || revision !== authState.revision) return;
      session.value = created; selectAgentSession(created); temporaryExists.value = false; temporaryText.value = "";
    }
    await sendAgentMessage(session.value.session_id, text, userMessage.clientRequestId, {
      message_start: data => {
        streamStarted = true;
        if (mounted.value && revision === authState.revision) void quotaPanel.value?.refresh();
        assistant.id = data.message_id;
        assistant.requestId = data.request_id || assistant.requestId;
        userMessage.requestId = data.request_id || userMessage.requestId;
      },
      citation: data => updateAssistantMessage(() => { streamStarted = true; assistant.citations.push(data); }),
      delta: data => updateAssistantMessage(() => { streamStarted = true; assistant.text += data.text; }),
      done: data => updateAssistantMessage(() => {
        terminalStatus = data?.status || 'completed';
        assistant.status = terminalStatus;
        assistant.errorCode = null;
      }),
      error: data => {
        const code = data?.code || 'agent_internal_error';
        updateAssistantMessage(() => {
          assistant.status = 'failed';
          assistant.errorCode = code;
        });
        throw new Error(code);
      },
    }, controller.signal);
    if (terminalStatus !== 'completed') throw new Error('incomplete_stream');
    updateAssistantMessage(() => {
      assistant.status = 'completed';
      assistant.errorCode = null;
    });
  } catch (error) {
    const code = error instanceof Error ? error.message : 'agent_internal_error';
    updateAssistantMessage(() => {
      if (controller.signal.aborted) {
        assistant.status = 'cancelled';
        assistant.errorCode = null;
      } else if (!streamStarted && previousSnapshot && isTransientBusyError(code)) {
        assistant.text = previousSnapshot.text;
        assistant.citations = previousSnapshot.citations;
        assistant.status = previousSnapshot.status;
        assistant.errorCode = previousSnapshot.errorCode;
        assistant.resetAt = previousSnapshot.resetAt;
      } else {
        if (!streamStarted && previousSnapshot) {
          assistant.text = previousSnapshot.text;
          assistant.citations = previousSnapshot.citations;
        }
        assistant.status = 'failed';
        assistant.errorCode = code;
        assistant.resetAt = error?.resetAt;
      }
    });
    if (generation === selectionGeneration && !controller.signal.aborted) {
      notify(failureNoticeText(code, error?.resetAt));
    }
  } finally {
    if (activeRequestController === controller) activeRequestController = null;
    if (mounted.value && revision === authState.revision) void quotaPanel.value?.refresh();
    if (mounted.value && generation === selectionGeneration) {
      sending.value = false;
      await nextTick(); conversation.value?.refresh();
    }
  }
}
function retry(message) {
  if (!canRetryMessage(message)) return;
  const index = messages.value.indexOf(message);
  if (index < 0) return;
  const previous = messages.value.slice(0, index).reverse().find(item => item.role === 'user');
  if (previous) void send({ userMessage: previous, assistantMessage: message });
}
async function rate(message, value) {
  if (!session.value || message.status !== 'completed') return;
  const next = message.rating === value ? null : value;
  try {
    await rateAgentMessage(session.value.session_id, message.id, next);
    message.rating = next;
  } catch { notify('暂时无法保存反馈，请稍后再试。'); }
}
async function refreshHistory(append = false) {
  if (authState.phase !== 'ready') {
    historyLoading.value = false;
    historyError.value = '登录状态尚未确认，请先重试。';
    return;
  }
  const generation = ++historyGeneration, revision = authState.revision;
  historyLoading.value = true; historyError.value = '';
  try {
    const result = await listAgentSessions(historyQuery.value, append ? historyOffset.value || 0 : 0);
    if (generation !== historyGeneration || revision !== authState.revision || !mounted.value) return;
    history.value = append ? [...history.value, ...result.items] : result.items;
    historyOffset.value = result.next_offset;
  } catch { if (generation === historyGeneration) historyError.value = '历史加载失败，请重试。'; }
  finally { if (generation === historyGeneration) historyLoading.value = false; }
}
async function chooseHistory(item) {
  if (sending.value && !session.value) return;
  if (!session.value) temporaryText.value = draft.value;
  menuItem.value = null; historyOpen.value = false; await loadConversation(item.session_id);
}
function newConversation() {
  if (sending.value && !session.value) return;
  if (!session.value && temporaryExists.value && !conversationError.value) { historyOpen.value = false; return; }
  selectionGeneration++; activeRequestController?.abort(); sending.value = false;
  session.value = null; messages.value = []; draft.value = temporaryText.value; nextBefore.value = null;
  conversationError.value = ''; wantedSessionId.value = null; loading.value = false;
  temporaryExists.value = true; selectAgentDraft(); menuItem.value = null; historyOpen.value = false;
}
async function openMenu(item, event) {
  if (menuItem.value?.session_id === item.session_id) { menuItem.value = null; return; }
  const rect = event.currentTarget.getBoundingClientRect(), overlay = drawer.value.getBoundingClientRect();
  menuStyle.value = {left: Math.max(8, Math.min(rect.right - overlay.left - 142, overlay.width - 150)) + 'px', top: Math.max(8, Math.min(rect.bottom - overlay.top + 4, overlay.height - 110)) + 'px'};
  menuItem.value = item; await nextTick(); document.querySelector('.conversation-menu button')?.focus();
}
async function togglePin(item) {
  if (menuBusy.value) return;
  menuBusy.value = true; const revision = authState.revision;
  try {
    const updated = await pinAgentSession(item.session_id, !item.is_pinned);
    if (revision !== authState.revision || !mounted.value) return;
    if (session.value?.session_id === item.session_id) session.value = updated;
    menuItem.value = null; await refreshHistory();
  } catch { if (revision === authState.revision) notify('置顶状态保存失败，请重试。'); }
  finally { menuBusy.value = false; }
}
async function deleteConversation(item) {
  if (!window.confirm('永久删除这段对话及其消息？')) return;
  if (menuBusy.value) return;
  menuBusy.value = true; const revision = authState.revision;
  try {
    await closeAgentSession(item.session_id);
    if (revision !== authState.revision || !mounted.value) return;
    if (session.value?.session_id === item.session_id) { temporaryExists.value = false; newConversation(); }
    menuItem.value = null;
    await refreshHistory();
  } catch { if (revision === authState.revision) notify('删除失败；生成中的对话请等待结束后再删除。'); }
  finally { menuBusy.value = false; }
}
async function olderMessages() {
  if (!session.value || !nextBefore.value || loading.value) return;
  const id = session.value.session_id, generation = selectionGeneration;
  loading.value = true;
  try {
    const page = await loadAgentMessages(id, nextBefore.value);
    if (generation !== selectionGeneration || !mounted.value) return;
    messages.value = [...page.messages.map(viewMessage), ...messages.value]; nextBefore.value = page.next_before;
  } catch { notify('较早消息加载失败，请重试。'); }
  finally { if (generation === selectionGeneration) loading.value = false; }
}
function keydown(event) {
  if (event.isComposing) return;
  if (event.key === 'Escape' && menuItem.value) { menuItem.value = null; drawer.value?.querySelector('.history-more')?.focus(); event.preventDefault(); return; }
  if (event.key === 'Escape') { if (!historyOpen.value && expanded.value) toggleExpanded(); historyOpen.value = false; }
  if (!historyOpen.value || event.key !== 'Tab') return;
  const nodes = [...drawer.value.querySelectorAll('button,a,input,textarea')].filter(node => !node.disabled);
  const first = nodes[0], last = nodes.at(-1);
  if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
}
function releaseDrawer() { for (const [node, value] of inerted) node.inert = value; inerted = []; }
watch(historyOpen, async open => {
  menuItem.value = null;
  if (open) {
    void refreshHistory();
    conversation.value?.stop(); previousFocus = document.activeElement; await nextTick();
    if (!mounted.value || !historyOpen.value || !drawer.value) return;
    inerted = [...document.querySelector('.phone-shell').children].filter(node => !node.classList.contains('history-overlay')).map(node => [node, node.inert]);
    for (const [node] of inerted) node.inert = true;
    drawer.value?.querySelector('button')?.focus({ preventScroll: true });
  } else { releaseDrawer(); if (previousFocus?.isConnected) previousFocus.focus({ preventScroll: true }); }
});
watch(() => authState.revision, () => {
  returnTarget = null;
  activeRequestController?.abort();
  selectionGeneration++; historyGeneration++; history.value = []; historyQuery.value = ''; historyOffset.value = null; nextBefore.value = null; conversationError.value = ''; wantedSessionId.value = null;
  messages.value = []; session.value = null; draft.value = ''; temporaryExists.value = false; temporaryText.value = ''; menuItem.value = null;
  historyOpen.value = false; sending.value = false; notice.value = '';
  if (mounted.value) router.replace('/onboarding');
}, { flush: 'sync' });
async function retryRestore() {
  if (await restoreSession()) void loadConversation(returnTarget?.sessionId ?? wantedSessionId.value);
}
onMounted(async () => {
  if (returnTarget?.revision !== authState.revision) returnTarget = null;
  if (authState.phase === 'ready') void loadConversation(returnTarget?.sessionId);
  restingViewportHeight = viewportHeight(); mounted.value = true;
  document.addEventListener('keydown', keydown);
  window.addEventListener('resize', queueLayout); window.addEventListener('scroll', queueLayout, { passive: true });
  window.visualViewport?.addEventListener('resize', queueLayout); window.visualViewport?.addEventListener('scroll', queueLayout);
  await nextTick(); if (!mounted.value) return;
  layoutObserver = new ResizeObserver(queueLayout);
  for (const node of [composerPanel.value, document.querySelector('.phone-shell'), document.querySelector('.bottom-nav')]) if (node) layoutObserver.observe(node);
  updateLayout();
});
onBeforeUnmount(() => {
  selectionGeneration++; historyGeneration++; mounted.value = false; clearTimeout(noticeTimer); cancelAnimationFrame(layoutFrame); cancelAnimationFrame(conversationScrollFrame); layoutObserver?.disconnect(); releaseDrawer();
  activeRequestController?.abort(); activeRequestController = null;
  document.removeEventListener('keydown', keydown);
  window.removeEventListener('resize', queueLayout); window.removeEventListener('scroll', queueLayout);
  window.visualViewport?.removeEventListener('resize', queueLayout); window.visualViewport?.removeEventListener('scroll', queueLayout);
});

const removeNativeBack = registerBackHandler(() => {
  if (historyOpen.value || expanded.value) {
    if (historyOpen.value) historyOpen.value = false;
    else if (expanded.value) toggleExpanded();
    return true;
  }
  return false;
});
onBeforeUnmount(removeNativeBack);
</script>

<template>
  <section class="agent-page" aria-label="LiLi 智能助手对话">
    <header class="chat-heading">
      <button ref="historyTrigger" v-sketch class="sketch history-button" type="button" aria-label="打开历史对话" aria-controls="lili-history" :aria-expanded="historyOpen" @click="historyOpen = true"><AgentIcon name="menu" /></button>
      <div class="heading-title"><h1>LiLi<span>智能助手</span></h1></div>
    </header>

    <ElasticList ref="conversation" class="conversation" role="region" aria-label="当前对话" @scroll-state="updateConversationFollowing">
      <p v-if="authState.phase === 'retryable'" class="session-retry" role="alert">暂时无法确认登录状态，对话还不能开始。<button type="button" @click="retryRestore">重试</button></p>
      <p v-if="authState.phase !== 'retryable' && conversationError" role="alert">{{ conversationError }}<button @click="loadConversation(wantedSessionId)">重新加载对话</button></p><button v-if="authState.phase === 'ready' && nextBefore" :disabled="loading" @click="olderMessages">加载较早消息</button><button v-if="authState.phase === 'ready' && messages.some(m => m.status === 'pending') && !sending" @click="loadConversation(session?.session_id)">刷新对话状态</button>
      <p v-if="authState.phase !== 'retryable' && loading" class="conversation-date">正在连接 LiLi…</p>
      <p v-else-if="authState.phase !== 'retryable' && !messages.length" class="conversation-date">校园里的事情，可以问问 LiLi</p>
      <article v-for="message in messages" :key="message.id" class="message" :class="`message-${message.role}`" :aria-label="message.role === 'user' ? '你的消息' : 'LiLi 的消息'">
        <div class="message-avatar" aria-hidden="true"><LiLiAvatar v-if="message.role === 'agent'" /><UserPlaneAvatar v-else /></div>
        <div class="message-content">
          <div v-sketch class="sketch pencil-fill message-bubble" :data-pencil="message.color">
            <div v-if="message.status === 'pending' && !message.text" class="thinking-message" role="status" aria-label="LiLi 正在准备回答"><span class="thinking-orbit" aria-hidden="true"><i></i><i></i><i></i></span><span>正在准备回答<span class="thinking-dots" aria-hidden="true"><i>·</i><i>·</i><i>·</i></span></span></div>
            <template v-else>
              <p v-if="message.text" class="message-text"><template v-for="(part, i) in segments(displayMessageText(message))" :key="i"><strong v-if="part.bold">{{ part.text }}</strong><template v-else>{{ part.text }}</template></template></p>
              <p v-if="messageStatusNote(message)" class="message-status-note" role="status">{{ messageStatusNote(message) }}</p>
            </template>
          </div>
          <div class="message-actions" :aria-label="message.role === 'agent' ? '助手消息操作' : '你的消息操作'">
            <button type="button" :disabled="!message.text" aria-label="复制消息" @click="copy(message)"><AgentIcon name="copy" /><span>复制</span></button>
            <button v-if="canRetryMessage(message)" type="button" :disabled="sending || loading" @click="retry(message)"><AgentIcon name="regenerate" /><span>重试</span></button>
            <template v-if="message.role === 'agent' && message.status === 'completed'"><button type="button" class="rating-action" :class="{ selected: message.rating === 'like' }" :aria-pressed="message.rating === 'like'" aria-label="点赞回答" @click="rate(message, 'like')"><AgentIcon name="like" /></button><button type="button" class="rating-action" :class="{ selected: message.rating === 'dislike' }" :aria-pressed="message.rating === 'dislike'" aria-label="点踩回答" @click="rate(message, 'dislike')"><AgentIcon name="dislike" /></button></template>
          </div>
          <ul v-if="message.role === 'agent' && message.citations.length" class="citation-list" aria-label="参考来源">
            <li v-for="citation in message.citations" :key="citation.rank">
              <AgentCitationCard :id="`citation-${message.id}-${citation.rank}`" :citation="citation" @navigate="rememberCitation($event, message, citation)" />
            </li>
          </ul>
        </div>
      </article>
    </ElasticList>

    <div class="composer-reservation" :style="{ height: `${reservedHeight}px` }" aria-hidden="true"></div>
    <Teleport v-if="mounted" to=".phone-shell">
    <section ref="composerPanel" class="composer-section" :class="{ 'is-expanded': expanded }" :style="{ bottom: `${panelBottom}px`, top: expanded ? `${panelTop}px` : undefined, '--composer-inset': `${panelInset}px` }" aria-label="消息输入区">
      <div v-sketch class="sketch composer-box">
        <ElasticTextarea ref="composer" v-model="draft" :expanded="expanded" @overflow="longDraft = $event" @focus="focusInput" @blur="blurInput" @send="send" />
        <button v-if="longDraft || expanded" class="composer-expand" type="button" :aria-label="expanded ? '取消全屏输入' : '全屏输入'" :title="expanded ? '取消全屏' : '全屏输入'" aria-controls="lili-draft-editor" :aria-expanded="expanded" @pointerdown.prevent @click="toggleExpanded"><AgentIcon :name="expanded ? 'contract' : 'expand'" /></button>
        <div class="composer-tools">
          <span class="composer-hint">回答基于公开信息</span>
          <button v-sketch class="sketch composer-tool send-button" data-pencil="yellow" type="button" :disabled="!ready" aria-label="发送消息" @click="send()"><AgentIcon name="send" /></button>
        </div>
      </div>
    </section>
    </Teleport>

    <Transition name="chat-toast"><p v-if="notice" v-sketch class="sketch chat-notice" data-pencil="yellow" role="status">{{ notice }}</p></Transition>

    <Teleport v-if="mounted" to=".phone-shell"><Transition name="history-slide"><div v-if="historyOpen" class="history-overlay" @click.self="menuItem ? menuItem = null : historyOpen = false"><aside id="lili-history" ref="drawer" v-sketch class="sketch history-drawer" data-pencil="mint" role="dialog" aria-modal="true" aria-labelledby="lili-history-title" @click="menuItem = null"><header><div><p>和 LiLi 的</p><h2 id="lili-history-title">小小对话簿</h2></div><button type="button" class="drawer-close" aria-label="关闭历史对话" @click="historyOpen = false"><AgentIcon name="close" /></button></header><form class="history-search" @submit.prevent="refreshHistory()"><input v-model="historyQuery" aria-label="查找历史对话" placeholder="查找对话…" /><button type="submit" :disabled="historyLoading">查找</button></form><button class="history-new" :disabled="loading" @click="newConversation">新建对话</button><ElasticList class="history-list" role="region" aria-label="历史对话列表"><button v-if="temporaryExists" v-sketch class="sketch history-item history-temporary" :data-pencil="!session ? 'yellow' : undefined" @click="newConversation">新对话<small>发送后保存</small></button><p v-if="historyError" role="alert">{{ historyError }}<button @click="refreshHistory()">重试</button></p><p v-if="historyLoading">正在加载历史…</p><p v-else-if="!history.length && !temporaryExists && !historyError" class="history-empty">这里还没有对话</p><div v-for="item in history" :key="item.session_id" class="history-entry"><button v-sketch class="sketch history-item" :data-pencil="session?.session_id === item.session_id ? 'yellow' : undefined" :aria-current="session?.session_id === item.session_id ? 'true' : undefined" @click="chooseHistory(item)"><AgentIcon name="chat" /><span><strong><span v-if="item.is_pinned" class="pin-marker">置顶 · </span>{{ item.title }}</strong><small>{{ new Date(item.updated_at).toLocaleString() }}</small></span></button><button class="history-more" type="button" :aria-label="`对话操作：${item.title}`" aria-haspopup="menu" :aria-expanded="menuItem?.session_id === item.session_id" :disabled="menuBusy" @click.stop="openMenu(item, $event)"><svg viewBox="0 0 36 16" aria-hidden="true"><path d="M6 5c4-1 5 5 1 6-4 1-6-4-1-6Zm12 0c4 0 4 6 0 6-4 0-4-5 0-6Zm12 0c4 1 3 6-1 6-4-1-3-6 1-6Z" /></svg></button></div><button v-if="historyOffset !== null" :disabled="historyLoading" @click="refreshHistory(true)">更多对话</button></ElasticList>
      <AgentQuota ref="quotaPanel" />
      <footer><div class="drawer-avatar"><LiLiAvatar /></div><p>校园生活，慢慢聊。</p></footer><div v-if="menuItem" v-sketch class="sketch conversation-menu" data-pencil="yellow" role="menu" aria-label="对话操作" :style="menuStyle" @click.stop><button role="menuitem" :disabled="menuBusy" @click="togglePin(menuItem)">{{ menuItem.is_pinned ? '取消置顶' : '置顶' }}</button><button role="menuitem" class="menu-delete" :disabled="menuBusy" @click="deleteConversation(menuItem)">删除</button></div></aside></div></Transition></Teleport>
  </section>
</template>

<style scoped>
.agent-page { position: relative; display: flex; flex: 1; flex-direction: column; min-height: 0; overflow: hidden; padding: 0 17px; }
.chat-heading { display: flex; flex: none; align-items: center; gap: 12px; padding: 2px 0 6px; }
.history-button { display: grid; place-items: center; width: 44px; height: 44px; padding: 8px; flex: none; background: transparent; }
.heading-title { display: flex; align-items: center; flex: 1; min-width: 0; height: 44px; }.heading-title h1 { margin: 0; line-height: 1; font-size: 28px; display: flex; align-items: baseline; gap: 10px; }.heading-title h1 span { font-size: 13px; letter-spacing: 0; -webkit-text-stroke: 0; color: var(--muted); }
.conversation { flex: 1; min-height: 0; padding: 0 2px; outline-offset: -3px; }
.session-retry { margin: 12px 8px; color: var(--ink); font-size: 14px; line-height: 1.7; letter-spacing: 0; text-align: center; }
.session-retry button { display: inline-block; min-height: 44px; margin-top: 8px; padding: 8px 12px; border: 0; background: transparent; color: var(--ink); font-size: 14px; text-decoration: underline; text-underline-offset: 3px; }
.conversation :deep(.elastic-list-content) { padding-bottom: 18px; }
.conversation,.attachments,.history-list,.edit-message { scrollbar-width: none; -ms-overflow-style: none; }
.conversation::-webkit-scrollbar,.attachments::-webkit-scrollbar,.history-list::-webkit-scrollbar,.edit-message::-webkit-scrollbar { display: none; width: 0; height: 0; }
.conversation-date { text-align: center; color: var(--muted); font-size: 10px; margin: 0 0 12px; letter-spacing: 2px; }.message { display: flex; gap: 6px; margin-bottom: 10px; }.message:last-child { margin-bottom: 0; }.message-user { flex-direction: row-reverse; }
.message-avatar { width: 43px; height: 47px; flex: none; margin-top: 3px; }.message-user .message-avatar { width: 43px; height: 47px; margin-top: 3px; }
.message-content { max-width: calc(100% - 49px); min-width: 0; }.message-user .message-content { max-width: calc(100% - 49px); }
.message-bubble { padding: 11px 16px 12px; min-height: 49px; background: transparent; }.message-text { margin: 0; font-size: 14px; line-height: 1.85; overflow-wrap: anywhere; white-space: pre-wrap; }.message-text strong { font-weight: 400; -webkit-text-stroke: .35px var(--ink); text-decoration: underline; text-decoration-color: #20304b44; text-decoration-thickness: 3px; text-underline-offset: 3px; }.message-status-note { margin: 0; font-size: 11px; line-height: 1.55; color: #8c3b32; }.message-text + .message-status-note { margin-top: 8px; padding-top: 6px; border-top: 1px dashed #20304b2b; }
.message-actions { display: flex; align-items: center; gap: 0; margin: 1px 1px 0; min-height: 34px; }.message-user .message-actions { justify-content: flex-end; }.message-actions button { display: inline-flex; align-items: center; justify-content: center; gap: 3px; padding: 7px 6px; min-height: 34px; border: 0; background: transparent; color: var(--muted); font-size: 10px; white-space: nowrap; }.message-actions .agent-icon { width: 14px; height: 14px; stroke-width: 1.8; }.message-actions .rating-action { min-width: 34px; }.message-actions .rating-action .agent-icon { width: 16px; height: 16px; }.message-actions .selected { color: #245888; }.message-actions .selected .agent-icon { fill: #9ac8f244; stroke-width: 2.2; }.message-actions button:disabled { opacity: .35; cursor: default; }
.citation-list { display: grid; grid-template-columns: minmax(0, 1fr); gap: 6px; margin: 6px 2px 2px; padding: 0; list-style: none; }
.thinking-message { display: flex; align-items: center; gap: 8px; min-height: 24px; font-size: 13px; white-space: nowrap; }.thinking-orbit { position: relative; display: block; width: 22px; height: 22px; flex: none; }.thinking-orbit i { position: absolute; width: 5px; height: 5px; background: var(--ink); border-radius: 45% 55% 50% 48%; opacity: .6; }.thinking-orbit i:nth-child(1) { left: 8px; top: 1px; }.thinking-orbit i:nth-child(2) { left: 1px; top: 13px; }.thinking-orbit i:nth-child(3) { right: 1px; top: 13px; }.thinking-dots { display: inline-flex; margin-left: 2px; }.thinking-dots i { font-style: normal; margin: 0 1px; }
.withdrawn-message { font-size: 11px; color: var(--muted); margin: 14px 8px; }.is-withdrawn .message-avatar { opacity: .45; }
.edit-message { display: block; width: 100%; resize: vertical; min-height: 60px; border: 0; background: transparent; font: inherit; font-size: 14px; line-height: 1.8; color: var(--ink); outline-offset: 2px; }.edit-actions { display: flex; gap: 15px; justify-content: flex-end; margin-top: 8px; }.edit-actions button { padding: 6px; background: transparent; border: 0; font-size: 12px; }.edit-actions button:last-child { color: #245888; }
.composer-reservation { flex: none; max-height: 100%; }
.composer-section { position: absolute; z-index: 60; left: 0; right: 0; display: flex; flex-direction: column; padding: 8px var(--composer-inset, 17px) 11px; background: #f8f4ea; }
.composer-box { position: relative; display: flex; align-items: flex-end; padding: 9px 9px 9px 15px; gap: 6px; background: transparent; }
.composer-box:focus-within { outline: 2px solid #456e9955; outline-offset: 1px; border-radius: 15px; }
.composer-tools { display: flex; flex: none; align-items: center; gap: 2px; }
.composer-hint { padding: 0 8px; color: var(--muted); font-size: 10px; white-space: nowrap; }
.composer-tool { display: grid; place-items: center; width: 44px; height: 44px; padding: 9px; background: transparent; }
.send-button .agent-icon { width: 24px; height: 24px; }.send-button:disabled { opacity: .65; cursor: default; }
.composer-expand { position: absolute; top: 8px; right: 10px; display: grid; place-items: center; width: 44px; height: 44px; padding: 11px; border: 0; background: transparent; color: var(--ink); }
.composer-expand .agent-icon { width: 22px; height: 22px; }
.composer-section.is-expanded { padding-top: calc(10px + var(--safe-top)); }
.is-expanded .attachments { display: none; }
.is-expanded .composer-box { flex: 1; min-height: 0; flex-direction: column; align-items: stretch; }
.is-expanded .composer-tools { align-self: flex-end; }
.composer-more { position: relative; }.attachment-menu { position: absolute; right: -42px; bottom: 52px; width: 154px; padding: 10px; z-index: 4; background: transparent; backdrop-filter: blur(15px); border-radius: 15px; transform-origin: 70% 100%; }.attachment-menu button { display: flex; align-items: center; gap: 10px; width: 100%; padding: 10px 8px; min-height: 44px; background: transparent; border: 0; font-size: 13px; }.attachment-menu .agent-icon { width: 22px; height: 22px; }
.attachments { display: flex; flex-wrap: nowrap; gap: 8px; overflow-x: auto; overflow-y: hidden; overscroll-behavior-x: contain; padding: 0 1px 2px; max-height: 65px; }.attachment { display: flex; flex: none; align-items: center; gap: 6px; padding: 9px 8px 9px 11px; max-width: 210px; font-size: 11px; background: transparent; }.attachment>span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }.attachment img { display: block; width: 30px; height: 30px; object-fit: cover; border-radius: 5px; }.attachment>.agent-icon { width: 24px; height: 24px; }.attachment button { display: grid; place-items: center; width: 28px; height: 28px; padding: 5px; flex: none; background: transparent; border: 0; }.attachment button .agent-icon { width: 16px; height: 16px; }
.chat-notice { position: absolute; z-index: 70; left: 50%; bottom: 90px; transform: translateX(-50%); width: max-content; max-width: calc(100% - 34px); padding: 13px 18px; font-size: 12px; text-align: center; background: transparent; backdrop-filter: blur(12px); border-radius: 15px; }
.history-overlay { position: absolute; inset: 0; z-index: 80; background: #20304b28; }.history-drawer { display: flex; flex-direction: column; width: 66.6667%; height: 100%; margin: 0; padding: calc(24px + var(--safe-top)) 15px calc(24px + var(--safe-bottom)); background: transparent; backdrop-filter: blur(22px); border-radius: 15px; overflow: hidden; }.history-drawer header { display: flex; align-items: center; justify-content: space-between; gap: 3px; margin-bottom: 22px; }.history-drawer header p { font-size: 11px; margin: 0 0 6px; color: var(--muted); }.history-drawer h2 { margin: 0; font-size: 22px; font-weight: 400; white-space: nowrap; }.drawer-close { display: grid; place-items: center; flex: none; width: 38px; height: 44px; padding: 8px; background: transparent; border: 0; }.drawer-close .agent-icon { width: 22px; height: 22px; }.history-list { min-height: 0; flex: 1; }.history-list h3 { font-size: 11px; color: var(--muted); font-weight: 400; margin: 15px 8px 8px; }.history-list h3:first-child { margin-top: 0; }.history-item { display: flex; gap: 7px; align-items: flex-start; width: 100%; padding: 15px 10px; margin-bottom: 10px; background: transparent; text-align: left; }.history-item>.agent-icon { width: 19px; height: 19px; margin-top: 2px; }.history-item>span { min-width: 0; flex: 1; }.history-item strong { font-size: 13px; font-weight: 400; display: block; line-height: 1.6; }.history-item small { display: block; font-size: 10px; color: var(--muted); margin-top: 5px; line-height: 1.6; }.history-drawer footer { display: flex; align-items: center; gap: 7px; margin-top: 12px; flex: none; }.drawer-avatar { width: 48px; height: 52px; }.history-drawer footer p { font-size: 11px; margin: 0; color: var(--muted); }
.history-empty { padding: 14px 8px; color: var(--muted); font-size: 12px; }
.sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0,0,0,0); white-space: nowrap; border: 0; }
.history-slide-enter-active,.history-slide-leave-active { transition: background-color .35s ease; }.history-slide-enter-active .history-drawer,.history-slide-leave-active .history-drawer { transition: transform .38s cubic-bezier(.22,1,.36,1); }.history-slide-enter-from,.history-slide-leave-to { background: transparent; }.history-slide-enter-from .history-drawer,.history-slide-leave-to .history-drawer { transform: translateX(-102%); }
.attachment-pop-enter-active,.attachment-pop-leave-active { transition: transform .18s ease, opacity .18s ease; }.attachment-pop-enter-from,.attachment-pop-leave-to { opacity: 0; transform: translateY(6px) scale(.97); }.chat-toast-enter-active,.chat-toast-leave-active { transition: opacity .2s ease; }.chat-toast-enter-from,.chat-toast-leave-to { opacity: 0; }
@media(prefers-reduced-motion:no-preference) { .thinking-orbit { animation: lili-think 2.8s linear infinite; }.thinking-dots i { animation: lili-dot 1.4s ease-in-out infinite; }.thinking-dots i:nth-child(2) { animation-delay: .18s; }.thinking-dots i:nth-child(3) { animation-delay: .36s; } }
@keyframes lili-think { to { transform: rotate(360deg); } }@keyframes lili-dot { 0%,70%,100% { opacity: .3; transform: translateY(0); }35% { opacity: 1; transform: translateY(-2px); } }
@media(max-width:359px) { .agent-page { padding: 0 10px; }.chat-heading { gap: 8px; }.heading-title h1 { font-size: 25px; }.message-avatar { width: 36px; height: 40px; }.message-user .message-avatar { width: 36px; height: 40px; }.message-content,.message-user .message-content { max-width: calc(100% - 41px); }.message-bubble { padding: 12px 13px; }.message-text { font-size: 13px; }.message-actions button { padding-left: 5px; padding-right: 5px; }.message-actions .rating-action { min-width: 29px; }.composer-box { padding-left: 12px; gap: 3px; }.composer-tools { gap: 0; }.history-drawer { padding-left: 10px; padding-right: 10px; }.history-drawer h2 { font-size: 19px; }.history-item { padding-left: 8px; padding-right: 8px; }.history-item strong { font-size: 12px; } }
@media(prefers-reduced-motion:reduce) { .history-slide-enter-active,.history-slide-leave-active,.history-slide-enter-active .history-drawer,.history-slide-leave-active .history-drawer,.attachment-pop-enter-active,.attachment-pop-leave-active,.chat-toast-enter-active,.chat-toast-leave-active { transition: none; } }
</style>

<style scoped>
.history-search { display:flex; gap:6px; margin-bottom:12px; } .history-search input { min-width:0; width:100%; font:inherit; border:1px solid #20304b44; border-radius:8px; padding:8px; background:#fff8; }
.history-search button,.history-new { font:inherit; background:transparent; border:0; color:var(--ink); min-height:40px; } .history-new { margin-bottom:8px; }
</style>

<style scoped>
.history-search button { flex: none; min-width: 48px; white-space: nowrap; }
.history-item strong { overflow-wrap: anywhere; }
</style>

<style scoped>
.history-entry { display: flex; align-items: center; gap: 4px; padding-bottom: 0; margin-bottom: 8px; }
.history-entry .history-item { flex: 1; min-width: 0; width: auto; margin: 0; padding: 10px 8px; }
.history-more { flex: none; display: grid; place-items: center; width: 36px; min-height: 44px; border: 0; background: transparent; color: var(--ink); }
.history-more svg { width: 26px; height: 16px; fill: currentColor; }.pin-marker { color: #32705b; font-size: 10px; }
.conversation-menu { position: absolute; z-index: 2; width: 142px; padding: 5px; background: #f8f4ea; box-shadow: 2px 4px 12px #20304b22; }
.conversation-menu button { display: block; width: 100%; min-height: 44px; padding: 8px 12px; text-align: left; border: 0; font: inherit; font-size: 13px; background: transparent; color: var(--ink); }.conversation-menu .menu-delete { color: #92333e; }.conversation-menu button:focus-visible { outline: 2px dashed #406b91; outline-offset: -4px; border-radius: 9px; background: #ffffff55; }
.history-temporary { min-height: 44px; align-items: center; flex-wrap: wrap; }.history-temporary small { font-size: 10px; color: var(--muted); }
</style>
