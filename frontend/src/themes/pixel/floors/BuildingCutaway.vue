<script setup lang="ts">
import { ref } from 'vue';
import Diorama from './Diorama.vue';

defineProps<{ floor: number; room: string | null }>();
const emit = defineEmits<{ floor: [level: number] }>();
const expanded = ref(true);
function choose(level: number) { expanded.value = true; emit('floor', level); }
</script>

<template>
  <section class="pixel-cutaway" aria-label="二教像素楼层示意">
    <header><strong>二教 · 楼层图鉴</strong><button type="button" :aria-expanded="expanded" @click="expanded = !expanded">{{ expanded ? '合拢楼板' : '展开楼板' }}</button></header>
    <Diorama :level="floor" :expanded="expanded" :room-id="room || ''" @choose="choose" @expand="expanded = !expanded"/>
    <small>屋顶和楼板间距为示意；选层、选教室与下方室内资料同步。</small>
  </section>
</template>

<style scoped>
.pixel-cutaway { background:#e5eac8; padding:9px; border:2px solid #687b52; box-shadow:inset 2px 2px #fff4c6; margin:8px 0; }
header { display:flex; align-items:center; justify-content:space-between; gap:6px; }
button { background:#fff0c8; border:1px solid #856537; padding:5px 8px; font:inherit; }
.diorama { max-height:260px; }.pixel-cutaway small { font-size:11px; }
</style>
