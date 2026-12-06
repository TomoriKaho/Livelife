<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue';
import { RouterLink } from 'vue-router';
import { authState } from '../api/auth';
import { personalRequest, type Recommendation, type RecommendationPage } from '../api/personalization';
import { safeSource, activityDetailRoute } from '../api/activities';
import { preferenceState } from '../state/preferences';
import { currentLocation, locationEnabled } from '../platform/location-tracker';

const props = withDefaults(defineProps<{ activityOnly?: boolean; compact?: boolean; refreshRevision?: number }>(), { activityOnly: false, compact: false, refreshRevision: 0 });
const items = ref<Recommendation[]>([]), loading = ref(false), error = ref(''), notice = ref(''), mode = ref('general'), next = ref<number | null>(null);
let generation = 0;
async function load(more = false) {
  const current = ++generation;
  loading.value = true; error.value = '';
  if (!more) { items.value = []; next.value = null; }
  const params = new URLSearchParams({ kind: props.activityOnly ? 'activity' : 'all', limit: props.compact ? '5' : '10', offset: String(more ? next.value || 0 : 0) });
  const location = currentLocation.value;
  if (preferenceState.loaded && preferenceState.value.personalized && locationEnabled.value && location && Date.now() - location.timestamp <= 120000 && Date.now() - location.timestamp >= -10000) {
    params.set('latitude', String(location.latitude)); params.set('longitude', String(location.longitude));
  }
  try {
    const page = await personalRequest<RecommendationPage>(`/recommendations?${params}`, 'GET', undefined, true);
    if (current !== generation) return;
    if (!Array.isArray(page.items) || !['general', 'personalized'].includes(page.mode)) throw new Error('推荐响应格式无效。');
    items.value = [...new Map([...items.value, ...page.items].map(item => [item.id, item])).values()];
    next.value = page.next_offset; notice.value = page.notice; mode.value = page.mode;
  } catch (cause) { if (current === generation) error.value = cause instanceof Error ? cause.message : '推荐读取失败，请重试。'; }
  finally { if (current === generation) loading.value = false; }
}
watch([() => authState.revision, () => preferenceState.revision, locationEnabled, () => props.refreshRevision], () => { void load(); }, { immediate: true });
onBeforeUnmount(() => { generation++; });
</script>
<template>
  <section class="recommendations" aria-label="真实校园推荐" :aria-busy="loading">
    <h2>{{ mode === 'personalized' ? '为你发现' : '近期校园信息' }}</h2>
    <p class="recommend-note">{{ notice || '只展示信息库中的有效内容。' }}</p>
    <p v-if="loading" role="status">正在查找校园信息…</p>
    <p v-if="error" role="alert">{{ error }} <button type="button" @click="load()">重试推荐</button></p>
    <p v-else-if="!loading && !items.length">暂时没有合适的候选，可以调整兴趣或稍后再来。</p>
    <article v-for="item in items" :key="item.id" v-sketch class="recommend-card sketch sketch-white">
      <small>{{ item.source_name || item.platform }} · {{ item.classification === 'agent' ? '兴趣分类' : '通用候选' }}</small>
      <h3>{{ item.title || '未提供标题' }}</h3><p>{{ item.excerpt }}</p>
      <ul><li v-for="reason in item.reasons" :key="reason">{{ reason }}</li></ul>
      <RouterLink v-if="item.kind === 'activity'" :to="activityDetailRoute(item)">查看活动详情</RouterLink>
      <a v-else-if="safeSource(item.source_url)" :href="item.source_url" target="_blank" rel="noopener noreferrer">查看来源原文</a>
      <small v-else>暂无可用的原文链接</small>
    </article>
    <button v-if="next !== null && !compact" v-sketch class="sketch" :disabled="loading" type="button" @click="load(true)">加载更多推荐</button>
  </section>
</template>
<style scoped>
.recommendations { display: grid; gap: 12px; min-width: 0; padding: 8px 2px 18px; }h2 { margin: 8px 0; font-size: 22px; }
.recommend-card { padding: 16px; min-width: 0; }.recommend-card h3 { font-size: 17px; line-height: 1.5; margin: 10px 0; }
p,small,li,h3,a { overflow-wrap: anywhere; }p,li { line-height: 1.7; font-size: 13px; }small,.recommend-note { color: var(--muted); }
ul { padding-left: 18px; }button,a { display: inline-block; min-height: 44px; padding: 10px 14px; background: transparent; color: var(--ink); }
</style>
