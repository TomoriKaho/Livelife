<script lang="ts">
export const pageMeta = { key: 'notifications', id: 'D-08', title: '消息通知', placeholder: '活动提醒与变更', nav: '', back: true, heading: false, footer: false };
</script>
<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { RouterLink, useRouter } from 'vue-router';
import { authState, readAuthToken } from '../api/auth';
import { personalRequest, type Inbox, type Notice } from '../api/personalization';
import { activityDetailRoute, safeSource } from '../api/activities';
import { synchronizeNotifications, notificationStatus } from '../platform/notifications';

const router = useRouter(), items = ref<Notice[]>([]), unread = ref(0), next = ref<number | null>(null), loading = ref(false), error = ref('');
let generation = 0;
async function load(more = false) {
  const current = ++generation; loading.value = true; error.value = '';
  if (!more) { items.value = []; unread.value = 0; next.value = null; }
  try {
    if (!readAuthToken()) throw new Error('请登录后查看自己的消息。');
    if (!more) { try { await synchronizeNotifications(); } catch { notificationStatus.value = '设备提醒暂未同步，仍可查看已保存的应用内消息。'; } }
    const result = await personalRequest<Inbox>(`/notifications?offset=${more ? next.value || 0 : 0}`);
    if (current !== generation) return;
    items.value = [...new Map([...items.value, ...result.items].map(item => [item.id, item])).values()]; unread.value = result.unread; next.value = result.next_offset;
  } catch (cause) { if (current === generation) error.value = cause instanceof Error ? cause.message : '消息读取失败。'; }
  finally { if (current === generation) loading.value = false; }
}
async function mark(item: Notice) {
  const current = generation;
  try { await personalRequest(`/notifications/${item.id}/read`, 'PUT'); if (current === generation && !item.read) { item.read = true; unread.value = Math.max(0, unread.value - 1); } }
  catch (cause) { if (current === generation) error.value = cause instanceof Error ? cause.message : '标记失败，请重试。'; }
}
function back() { if (router.options.history.state.back) router.back(); else void router.replace('/map'); }
watch(() => authState.revision, () => load()); onMounted(() => load()); onBeforeUnmount(() => { generation++; });
</script>
<template>
  <section class="inbox"><button type="button" @click="back">返回</button><h1 id="page-title" tabindex="-1">消息通知</h1>
    <p>未读 {{ unread }} 条 · 本期仅应用内通知与 Android 本地提醒</p><p class="note">{{ notificationStatus }}</p>
    <button :disabled="loading" type="button" @click="load()">刷新消息</button>
    <p v-if="loading" role="status">正在读取消息…</p><p v-if="error" role="alert">{{ error }}</p>
    <p v-else-if="!loading && !items.length">暂时没有消息，收藏活动后可在通知设置中开启提醒。</p>
    <article v-for="item in items" :key="item.id" v-sketch class="notice sketch sketch-white"><small>{{ item.read ? '已读' : '未读' }} · {{ new Date(item.created_at).toLocaleString('zh-CN', {timeZone:'Asia/Shanghai'}) }}（北京时间）</small>
      <h2>{{ item.title }}</h2><p>{{ item.body }}</p>
      <RouterLink v-if="item.target_kind === 'activity'" :to="activityDetailRoute({ id: item.activity_id })" @click="mark(item)">查看活动详情</RouterLink>
      <a v-else-if="safeSource(item.source_url)" :href="item.source_url" target="_blank" rel="noopener noreferrer" @click="mark(item)">查看来源原文</a>
      <button v-if="!item.read" type="button" @click="mark(item)">标为已读</button>
    </article><button v-if="next !== null" :disabled="loading" type="button" @click="load(true)">加载更多消息</button>
  </section>
</template>
<style scoped>
.inbox { display: grid; gap: 12px; padding-bottom: 24px; min-width: 0; }.notice { padding: 18px; min-width: 0; }h2 { font-size: 18px; }p,small,h2 { overflow-wrap: anywhere; line-height: 1.7; }.note,small { color: var(--muted); }button,a { display: inline-block; padding: 12px; min-height: 44px; background: transparent; color: var(--ink); }
</style>
