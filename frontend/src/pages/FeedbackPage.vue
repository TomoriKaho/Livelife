<script lang="ts">
export const pageMeta = { key: 'feedback', id: 'D-07-feedback', title: '我的反馈', placeholder: '反馈历史与处理进度', label: 'FEEDBACK', eyebrow: '', icon: 'user', accent: 'yellow', nav: 'more', back: false, heading: false, footer: false };
</script>
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, watch } from 'vue';
import { useRoute, useRouter, RouterLink } from 'vue-router';
import { authState, readAuthToken } from '../api/auth';
import { feedbackHistoryDriver, feedbackStatuses } from '../api/feedback-history';
import { createFeedbackHistory } from './more/feedback-history-core';
const route = useRoute(), router = useRouter();
const history = createFeedbackHistory(feedbackHistoryDriver, () => readAuthToken() ? `${authState.revision}:${readAuthToken()}` : null);
history.state = reactive(history.state);
const state = history.state;
const signedIn = computed(() => { void authState.revision; return !!readAuthToken(); });
const selected = computed(() => typeof route.query.id === 'string' ? route.query.id : '');
const date = (value: string) => new Date(value).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' });
const refresh = () => selected.value ? history.select(selected.value) : history.load();
watch(selected, () => { if (signedIn.value) void refresh(); }, { immediate: true });
watch(() => authState.revision, () => {
  history.clear();
  if (selected.value) void router.replace('/feedback');
  else if (signedIn.value) void history.load();
}, { flush: 'sync' });
const focus = () => { if (!document.hidden && signedIn.value) void refresh(); };
onMounted(() => { window.addEventListener('focus', focus); document.addEventListener('visibilitychange', focus); });
onBeforeUnmount(() => { history.clear(); window.removeEventListener('focus', focus); document.removeEventListener('visibilitychange', focus); });
</script>
<template>
  <section class="feedback-history" aria-labelledby="feedback-title">
    <header><RouterLink :to="selected ? '/feedback' : '/more'">← {{ selected ? '返回我的反馈' : '返回我的' }}</RouterLink><h1 id="feedback-title">{{ selected ? '反馈详情' : '我的反馈' }}</h1></header>
    <p class="hint">只显示你提交的反馈和公开进度说明。时间为北京时间。</p>
    <p v-if="!signedIn"><RouterLink to="/onboarding">登录后查看自己的反馈</RouterLink></p>
    <template v-else-if="selected">
      <button class="action" :disabled="state.detailLoading" @click="refresh">刷新进度</button>
      <p v-if="state.detailLoading" role="status">正在读取反馈…</p>
      <div v-if="state.detailError" role="alert">{{ state.detailError }} <button class="action" @click="refresh">重试</button></div>
      <article v-if="state.detail" v-sketch class="feedback-card sketch sketch-white">
        <h2>{{ feedbackStatuses[state.detail.status] }}</h2>
        <p class="identifier">反馈编号：{{ state.detail.id }}</p>
        <p class="hint">提交于 {{ date(state.detail.submitted_at) }}</p>
        <h3>反馈内容</h3><p class="body">{{ state.detail.content }}</p>
        <h3>公开进度说明</h3><p class="body">{{ state.detail.public_note || '暂无补充说明，请以当前处理状态为准。' }}</p>
        <p class="hint">{{ state.detail.updated_at ? `最近更新：${date(state.detail.updated_at)}` : '尚未记录公开进度更新时间' }}</p>
      </article>
    </template>
    <template v-else>
      <button class="action" :disabled="state.loading" @click="history.load()">刷新反馈列表</button>
      <p v-if="state.loading" role="status">正在读取反馈…</p>
      <div v-if="state.error" role="alert">{{ state.error }} <button class="action" @click="history.load(state.items.length > 0)">重试</button></div>
      <p v-else-if="state.loaded && !state.items.length">还没有提交过反馈。<RouterLink to="/more?pane=help">去提交反馈</RouterLink></p>
      <article v-for="item in state.items" :key="item.id" v-sketch class="feedback-card sketch sketch-white">
        <h2>{{ feedbackStatuses[item.status] }}</h2><p class="body">{{ item.content }}</p>
        <p class="identifier">编号：{{ item.id }}</p><p class="hint">{{ date(item.submitted_at) }}</p>
        <p v-if="item.public_note" class="body">{{ item.public_note }}</p>
        <RouterLink class="action" :to="{ path: '/feedback', query: { id: item.id } }">查看详情与进度</RouterLink>
      </article>
      <button v-if="state.next !== null" class="action" :disabled="state.loading" @click="history.load(true)">加载更多反馈</button>
    </template>
  </section>
</template>
<style scoped>
.feedback-history { display: grid; gap: 14px; padding: 8px 4px 24px; min-width: 0; }h1 { font-size: 25px; margin: 12px 0; }h2 { font-size: 18px; margin: 4px 0 12px; }h3 { font-size: 15px; }.feedback-card { padding: 18px; min-width: 0; overflow-wrap: anywhere; }.body { white-space: pre-wrap; overflow-wrap: anywhere; font-size: 14px; line-height: 1.8; }.identifier { font-size: 12px; overflow-wrap: anywhere; user-select: text; }.hint { color: var(--muted); font-size: 13px; line-height: 1.8; }.action, header a { display: inline-flex; min-height: 44px; align-items: center; padding: 10px 14px; color: var(--ink); background: transparent; font: inherit; box-sizing: border-box; }button:disabled { opacity: .55; }
</style>
