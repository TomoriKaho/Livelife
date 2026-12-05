<script lang="ts">
// 详情不归属任何一个底部 Tab。返回、收藏和变更依据由本页绘制。
export const pageMeta = {
  key: 'detail',
  id: 'D-03',
  title: '活动详情',
  placeholder: '活动介绍与变更依据',
  label: 'DETAIL',
  eyebrow: 'A CLOSER LOOK',
  icon: 'pencil',
  accent: 'mint',
  nav: '',
  back: true,
  heading: false,
  footer: false,
};
</script>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import FavoriteButton from '../components/FavoriteButton.vue';
import { fetchActivity, activityLabels, safeSource, type ActivityDetail } from '../api/activities';
import { timeLabel } from './calendar/time';
const route = useRoute(), router = useRouter();
const detail = ref<ActivityDetail | null>(null), loading = ref(false), error = ref('');
const formatTimestamp = (value: string) => new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', dateStyle: 'medium', timeStyle: 'short', hour12: false }).format(new Date(value));
const factTime = (value: unknown) => typeof value !== 'string' ? '日期或时间未提供' : /^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}（时刻未提供）` : Number.isFinite(Date.parse(value)) ? `${formatTimestamp(value)}（北京时间）` : '日期或时间未提供';
const item = computed(() => detail.value?.information);
let generation = 0, controller: AbortController | null = null;
async function reload() {
  const current = ++generation; controller?.abort();
  const active = new AbortController(); controller = active;
  detail.value = null; error.value = ''; loading.value = true;
  const timer = setTimeout(() => active.abort(), 15000);
  try {
    const id = typeof route.query.id === 'string' ? route.query.id : '';
    if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id)) throw new Error('请提供有效的活动链接。');
    const result = await fetchActivity(id, active.signal);
    if (generation === current) detail.value = result;
  } catch (cause) {
    if (generation === current) error.value = active.signal.aborted ? '活动读取超时，请重试。' : cause instanceof Error ? cause.message : '活动读取失败。';
  } finally { clearTimeout(timer); if (generation === current) loading.value = false; }
}
function back() { if (router.options.history.state.back) router.back(); else void router.replace('/calendar'); }
watch(() => route.query.id, reload, { immediate: true });
onBeforeUnmount(() => { generation++; controller?.abort(); });
</script>
<template>
  <section class="detail-page">
    <button v-sketch class="sketch back" type="button" @click="back">返回</button>
    <p v-if="loading" role="status">正在读取活动详情…</p>
    <div v-if="error" role="alert"><p>{{ error }}</p><button v-sketch class="sketch" type="button" @click="reload">重新加载</button></div>
    <article v-if="item && detail" v-sketch class="detail-card sketch sketch-white">
      <p>{{ item.source_name || item.platform }}</p>
      <h1>{{ item.title || '未提供标题' }}</h1>
      <strong v-if="activityLabels[item.activity_status]" class="activity-state" role="status">{{ activityLabels[item.activity_status] }}</strong>
      <p>{{ timeLabel(item) }}</p>
      <p>{{ item.activity_location || (detail.attendance === 'online' ? '线上活动' : '地点待确认') }}</p>
      <p v-if="detail.registration_text">{{ detail.registration_text }}</p>
      <FavoriteButton :id="item.id" :platform="item.platform" />
      <h2>原始活动说明</h2>
      <p class="body">{{ item.content.split('\n[活动变更依据]\n', 1)[0] }}</p>
      <a v-if="safeSource(item.source_url)" :href="item.source_url" target="_blank" rel="noopener noreferrer">查看来源原文</a>
      <p v-else>暂无原文链接</p>
      <small>获取时间：{{ formatTimestamp(item.fetched_at) }}（北京时间）</small>
      <section v-if="detail.changes.length" aria-label="活动变更记录">
        <h2>活动变更</h2>
        <article v-for="change in detail.changes" :key="change.revision" class="change-record">
          <h3>第 {{ change.revision }} 次变更 · {{ activityLabels[String(change.after.activity_status)] || '恢复举办' }}</h3>
          <p>{{ formatTimestamp(change.announced_at) }}（北京时间）</p>
          <p v-if="change.before.activity_start_at !== change.after.activity_start_at || change.before.activity_date !== change.after.activity_date">原开始：{{ factTime(change.before.activity_start_at || change.before.activity_date) }} → 当前：{{ factTime(change.after.activity_start_at || change.after.activity_date) }}</p>
          <p v-if="change.before.activity_end_at !== change.after.activity_end_at || change.before.activity_end_date !== change.after.activity_end_date">原结束：{{ factTime(change.before.activity_end_at || change.before.activity_end_date) }} → 当前：{{ factTime(change.after.activity_end_at || change.after.activity_end_date) }}</p>
          <p v-if="change.before.activity_location !== change.after.activity_location">原地点：{{ change.before.activity_location || '未知' }} → 新地点：{{ change.after.activity_location || '待定' }}</p>
          <blockquote>{{ change.evidence.change_quote }}</blockquote>
          <a v-if="safeSource(change.evidence.source_url)" :href="change.evidence.source_url" target="_blank" rel="noopener noreferrer">查看变更公告原文</a>
        </article>
      </section>
    </article>
  </section>
</template>
<style scoped>
.detail-page { display: flex; flex-direction: column; gap: 14px; padding: 6px 0 24px; }
.back { align-self: flex-start; min-width: 64px; min-height: 44px; padding: 8px 16px; border: 0; background: transparent; }
.detail-card { padding: 20px; min-width: 0; }
h1 { font-size: 26px; line-height: 1.35; overflow-wrap: anywhere; }
h2 { font-size: 20px; } h3 { font-size: 16px; }
p, blockquote { line-height: 1.6; overflow-wrap: anywhere; }
.body { white-space: pre-wrap; margin: 24px 0; }
small { display: block; margin: 18px 0; color: var(--muted); overflow-wrap: anywhere; }
a { color: #28689a; display: inline-block; padding: 8px 0; }
.activity-state { display: inline-block; background: #ffeb99; padding: 6px 12px; }
.change-record { border-top: 1px dashed var(--muted); padding: 12px 0; }
blockquote { margin: 10px 0; border-left: 3px solid #7ec9a8; padding-left: 12px; white-space: pre-wrap; }
</style>
