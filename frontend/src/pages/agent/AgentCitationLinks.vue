<script setup lang="ts">
import { computed } from 'vue';
import type { AgentCitation } from '../../api/agent';
import { activityDetailRoute, isActivityId, safeSource } from '../../api/activity-contract';
import { activityMapRoute } from '../map/activity-route';

const props = defineProps<{ citation: AgentCitation }>();
const emit = defineEmits<{ navigate: [event: MouseEvent] }>();
const activityId = computed(() => props.citation.resource_type === 'activity'
  && isActivityId(props.citation.information_id) ? props.citation.information_id : null);
const mapRoute = computed(() => activityMapRoute(activityId.value, props.citation.map_building_id));
</script>

<template>
  <div class="citation-actions">
    <RouterLink v-if="activityId" :to="activityDetailRoute({ id: activityId })" data-action="detail" @click="emit('navigate', $event)">查看活动</RouterLink>
    <RouterLink v-if="mapRoute" :to="mapRoute" data-action="map" @click="emit('navigate', $event)">在地图查看</RouterLink>
    <a v-if="safeSource(citation.source_url)" class="citation-link" :aria-label="`查看来源 ${citation.rank} 的原文`" :href="citation.source_url" target="_blank" rel="noopener noreferrer">原文 ↗</a>
    <small v-else>暂无可用原文</small>
  </div>
</template>

<style scoped>
.citation-actions { display: flex; flex-wrap: wrap; gap: 0 14px; }
.citation-actions a { display: inline-flex; align-items: center; min-height: 32px; color: #245888; font-size: 12px; }
</style>
