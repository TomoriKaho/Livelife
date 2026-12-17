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
import { fetchActivity, activityLabels, activityLocationLabel, safeSource } from '../api/activities';
import { timeLabel } from './calendar/time';
import { createDetailLoader, emptyDetailState } from './detail/load';
import { activityMapRoute } from './map/activity-route';
const route = useRoute(), router = useRouter();
const state = ref(emptyDetailState());
const detail = computed(() => state.value.detail);
const loader = createDetailLoader(fetchActivity, next => { state.value = next; });
const errorTitle = computed(() => ({ 'invalid-link': '活动链接不完整', unavailable: '活动不存在或已下架', network: '暂时无法连接', timeout: '读取超时', service: '暂时无法读取活动', response: '暂时无法读取活动' })[state.value.errorKind || 'service']);
const formatTimestamp = (value: string) => Number.isFinite(Date.parse(value)) ? new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', dateStyle: 'medium', timeStyle: 'short', hour12: false }).format(new Date(value)) : '未知';
const factTime = (value: unknown) => typeof value !== 'string' ? '日期或时间未提供' : /^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}（时刻未提供）` : Number.isFinite(Date.parse(value)) ? `${formatTimestamp(value)}（北京时间）` : '日期或时间未提供';
const item = computed(() => detail.value?.information);
const mapRoute = computed(() => activityMapRoute(item.value?.id, item.value?.place?.building_id));
const originalContent = computed(() => item.value?.content.split('\n[活动变更依据]\n', 1)[0].trim() || '暂无活动说明');
const sourceLinks = computed(() => {
  const entries = [{ source_url: item.value?.source_url, title: item.value?.source_name || '活动来源原文', platform: item.value?.platform }, ...(detail.value?.sources || [])];
  const seen = new Set<string>();
  return entries.filter(entry => safeSource(entry.source_url) && !seen.has(entry.source_url) && seen.add(entry.source_url));
});
const attendanceLabels: Record<string, string> = { online: '线上活动', offline: '线下活动', hybrid: '线上与线下', unknown: '参与方式未提供' };
const attendanceLabel = computed(() => attendanceLabels[detail.value?.attendance || 'unknown']);
function reload() { return loader.reload(route.query.id); }
function back() { if (router.options.history.state.back) router.back(); else void router.replace('/calendar'); }
watch(() => route.query.id, reload, { immediate: true });
onBeforeUnmount(loader.dispose);
</script>
<template>
  <section class="detail-page" :aria-busy="state.loading">
    <button v-sketch class="sketch back" type="button" @click="back">返回</button>
    <p v-if="state.loading" role="status">正在读取活动详情…</p>
    <div v-if="state.error" v-sketch class="detail-card detail-error sketch sketch-white" role="alert" :data-error-kind="state.errorKind">
      <h1 id="page-title" tabindex="-1">{{ errorTitle }}</h1><p>{{ state.error }}</p>
      <p v-if="state.errorKind === 'unavailable'">该链接对应的活动可能已被移除，请返回活动列表查看其他活动。</p>
      <RouterLink v-if="state.errorKind === 'invalid-link'" to="/calendar">查看活动日历</RouterLink>
      <button v-else v-sketch class="sketch retry" type="button" @click="reload">重新加载</button>
    </div>
    <article v-if="item && detail" v-sketch class="detail-card sketch sketch-white">
      <p class="detail-eyebrow">ACTIVITY / 活动详情</p>
      <h1 id="page-title" tabindex="-1">{{ item.title || '未提供标题' }}</h1>
      <strong v-if="activityLabels[item.activity_status]" class="activity-state" role="status">{{ activityLabels[item.activity_status] }}</strong>
      <dl class="detail-facts">
        <div><dt>活动时间</dt><dd>{{ timeLabel(item) }}</dd></div>
        <div><dt>活动地点</dt><dd>{{ activityLocationLabel(detail) }}</dd></div>
        <div><dt>参与方式</dt><dd>{{ attendanceLabel }}</dd></div>
        <div><dt>报名说明</dt><dd>{{ detail.registration_text || '未提供报名说明' }}</dd></div>
      </dl>
      <div class="detail-actions">
        <FavoriteButton :id="item.id" :platform="item.platform" />
        <RouterLink v-if="mapRoute" v-sketch class="sketch map-link" data-pencil="blue" :to="mapRoute">前往地图</RouterLink>
      </div>
      <h2>原始活动说明</h2>
      <p class="body">{{ originalContent }}</p>
      <section class="detail-source" aria-label="活动来源">
        <h2>来源与更新</h2>
        <dl class="detail-facts">
          <div><dt>来源名称</dt><dd>{{ item.source_name || '来源名称未提供' }}</dd></div>
          <div><dt>来源平台</dt><dd>{{ item.platform }}</dd></div>
          <div><dt>发布时间</dt><dd>{{ item.published_at ? `${formatTimestamp(item.published_at)}（北京时间）` : '发布时间未知' }}</dd></div>
          <div><dt>获取时间</dt><dd>{{ formatTimestamp(item.fetched_at) }}（北京时间）</dd></div>
          <div><dt>信息更新时间</dt><dd>{{ formatTimestamp(item.processed_at) }}（北京时间）</dd></div>
        </dl>
        <ul v-if="sourceLinks.length" class="source-links"><li v-for="source in sourceLinks" :key="`${source.platform}:${source.source_url}`">
          <a :href="source.source_url || undefined" target="_blank" rel="noopener noreferrer">查看来源原文 · {{ source.title || source.platform }}</a>
        </li></ul>
        <p v-else>暂无可用的原文链接</p>
      </section>
      <section v-if="detail.changes.length" aria-label="活动变更记录">
        <h2>活动变更</h2>
        <article v-for="change in detail.changes" :key="change.revision" class="change-record">
          <h3>第 {{ change.revision }} 次变更 · {{ activityLabels[String(change.after.activity_status)] || '恢复举办' }}</h3>
          <p>{{ formatTimestamp(change.announced_at) }}（北京时间）</p>
          <small>信息确认：{{ formatTimestamp(change.processed_at) }}（北京时间）</small>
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
.detail-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 0 10px; }
.map-link { display: inline-flex; align-items: center; min-height: 44px; padding: 8px 14px; color: var(--ink); font-size: 12px; text-decoration: none; }
.detail-eyebrow { font-size: 11px; letter-spacing: .1em; color: var(--muted); }
.detail-facts { display: grid; gap: 12px; margin: 20px 0; }
.detail-facts div { min-width: 0; display: grid; gap: 3px; }
dt { color: var(--muted); font-size: 12px; } dd { margin: 0; line-height: 1.6; overflow-wrap: anywhere; white-space: pre-wrap; }
.detail-source { border-top: 1px dashed var(--muted); padding-top: 8px; }
.source-links { list-style: none; padding: 0; }
.retry { min-height: 44px; padding: 8px 16px; background: transparent; border: 0; }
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
