<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { authState } from '../../api/auth';
import { loadAgentQuota, type AgentQuota } from '../../api/agent';

const quota = ref<AgentQuota | null>(null);
const loading = ref(false);
const localTime = new Intl.DateTimeFormat('zh-CN', {
  month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false,
});
const percent = new Intl.NumberFormat('zh-CN', { style: 'percent', maximumFractionDigits: 2 });
const remainingLabel = computed(() => {
  const current = quota.value;
  if (!current) return loading.value ? '读取中…' : '暂时无法读取';
  return percent.format(current.limit ? current.remaining / current.limit : 0);
});
let request: AbortController | undefined;
let timer: ReturnType<typeof setTimeout> | undefined;

function clear() {
  clearTimeout(timer);
  request?.abort();
  request = undefined;
  quota.value = null;
  loading.value = false;
}

async function refresh() {
  clear();
  if (!navigator.onLine || document.hidden) return;
  const active = new AbortController();
  request = active;
  loading.value = true;
  try {
    const result = await loadAgentQuota(active.signal);
    if (request !== active) return;
    quota.value = result;
    // A disconnected stream may settle after our first read. While its reservation
    // remains, refresh periodically. Otherwise wake only at the server's reset.
    const untilReset = Date.parse(result.reset_at) - Date.now();
    const nextRead = untilReset > 0 ? untilReset + 50 : 15_000;
    timer = setTimeout(refresh, Math.min(nextRead, result.reserved ? 15_000 : 86_400_000));
  } catch {
    // Reopening the drawer or reconnecting will retry the read.
  } finally {
    if (request === active) loading.value = false;
  }
}

function visibilityChanged() {
  if (document.hidden) clear();
  else void refresh();
}

watch(() => authState.revision, clear, { flush: 'sync' });
onMounted(() => {
  void refresh();
  window.addEventListener('online', refresh);
  window.addEventListener('offline', clear);
  document.addEventListener('visibilitychange', visibilityChanged);
});
onBeforeUnmount(() => {
  clear();
  window.removeEventListener('online', refresh);
  window.removeEventListener('offline', clear);
  document.removeEventListener('visibilitychange', visibilityChanged);
});
defineExpose({ refresh });
</script>

<template>
  <div class="agent-quota">
    <p>今日剩余额度 {{ remainingLabel }}</p>
    <p class="quota-reset">下次刷新 <time v-if="quota" :datetime="quota.reset_at">{{ localTime.format(new Date(quota.reset_at)) }}</time><template v-else>—</template></p>
  </div>
</template>

<style scoped>
.agent-quota { flex: none; margin-top: 8px; padding-top: 4px; border-top: 1px dashed #20304b44; font-size: 12px; color: var(--ink); }
.agent-quota p { margin: 4px 0; }
.quota-reset { color: var(--muted, #59677a); }
</style>
