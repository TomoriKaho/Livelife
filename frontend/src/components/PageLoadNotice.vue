<script setup lang="ts">
withDefaults(defineProps<{ state?: 'loading' | 'error' }>(), { state: 'loading' });
function reload() { window.location.reload(); }
</script>

<template>
  <section class="page-load-notice" :class="`is-${state}`" :role="state === 'loading' ? 'status' : 'alert'" aria-live="polite">
    <template v-if="state === 'loading'">
      <span class="page-load-dots" aria-hidden="true"><i></i><i></i><i></i></span>
      <p>页面加载中…</p>
    </template>
    <template v-else>
      <p>页面加载失败，请检查网络后重试。</p>
      <button v-sketch class="sketch" type="button" @click="reload">重新加载</button>
    </template>
  </section>
</template>

<style scoped>
.page-load-notice { display: grid; justify-items: center; gap: 14px; padding: 64px 16px; text-align: center; color: var(--ink); }
.page-load-notice p { margin: 0; font-size: 15px; line-height: 1.6; }
.page-load-dots { display: inline-flex; gap: 7px; }
.page-load-dots i { width: 9px; height: 9px; border-radius: 50%; background: var(--ink); opacity: .25; animation: page-load-pulse 1s ease-in-out infinite; }
.page-load-dots i:nth-child(2) { animation-delay: .15s; }
.page-load-dots i:nth-child(3) { animation-delay: .3s; }
.page-load-notice button { min-height: 44px; padding: 10px 22px; border: 1.6px solid var(--ink); border-radius: 12px; background: var(--yellow); color: var(--ink); }
@keyframes page-load-pulse { 0%, 100% { opacity: .25; transform: translateY(0); } 50% { opacity: 1; transform: translateY(-3px); } }
@media (prefers-reduced-motion: reduce) { .page-load-dots i { animation: none; opacity: .7; } }
</style>
