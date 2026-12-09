<script setup lang="ts">
import { computed } from 'vue';
import { appearance, appearanceNames, appearanceNotice, setAppearance } from './appearance';
const next = computed(() => appearance.value === 'pixel' ? 'default' : 'pixel');
</script>

<template>
  <button class="appearance-shortcut" type="button" :aria-label="'切换到' + appearanceNames[next]" :title="'切换到' + appearanceNames[next]" @click="setAppearance(next)">
    <svg viewBox="0 0 20 20" aria-hidden="true" shape-rendering="crispEdges">
      <path fill="currentColor" d="M2 2h7v7H2zM11 2h7v7h-7zM2 11h7v7H2zM11 11h7v7h-7z"/>
      <path fill="#eeba68" d="M3 3h5v5H3z"/><path fill="#87b678" d="M12 3h5v5h-5z"/><path fill="#92c4d3" d="M3 12h5v5H3z"/><path fill="#dfa492" d="M12 12h5v5h-5z"/>
    </svg>
  </button>
  <span v-if="appearanceNotice" role="status" class="shortcut-status">{{ appearanceNotice }}</span>
</template>

<style scoped>
.appearance-shortcut { width:36px; height:40px; display:grid; place-items:center; flex:none; padding:6px; border:0; background:transparent; }
svg { width:20px; height:20px; }
.shortcut-status { position:absolute; z-index:25; top:100%; right:8px; max-width:85%; background:var(--shell-paper); padding:6px; border:1px solid var(--muted); font-size:12px; }
</style>
