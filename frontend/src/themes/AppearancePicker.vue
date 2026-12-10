<script setup lang="ts">
import { appearance, appearanceNames, appearanceNotice, setAppearance } from './appearance';
</script>

<template>
  <section class="appearance-picker" aria-label="界面风格选择">
    <p>风格保存在此设备，不随账号切换。</p>
    <button v-for="(name, key) in appearanceNames" :key="key" v-sketch class="theme-option sketch sketch-white"
      type="button" :aria-pressed="appearance === key" @click="setAppearance(key)">
      <span class="theme-sample" :class="key" aria-hidden="true"><i></i><i></i><i></i></span>
      <span><strong>{{ name }}</strong><small>{{ key === 'pixel' ? '木牌、草地和阶梯像素边框' : '黑铅勾线、彩铅平涂和小赖字体' }}</small></span>
      <b>{{ appearance === key ? '✓ 当前' : '选择' }}</b>
    </button>
    <p v-if="appearanceNotice" role="status">{{ appearanceNotice }}</p>
  </section>
</template>

<style scoped>
.appearance-picker > p { color: var(--muted); font-size: 13px; }
.theme-option { width: 100%; display: flex; align-items: center; gap: 10px; padding: 13px 10px; margin-block: 10px; background: transparent; text-align: left; }
.theme-option small,.theme-option strong { display: block; }
.theme-option small { font-size: 11px; color: var(--muted); margin-top: 4px; }
.theme-option b { margin-inline-start: auto; white-space: nowrap; font-size: 12px; }
.theme-sample { flex: none; display: flex; gap: 3px; }
.theme-sample i { width: 10px; height: 20px; border: 1px solid #594830; }
.theme-sample.default i { border-radius: 45%; transform: rotate(10deg); }
.default i:nth-child(1) { background: #ffe153; }.default i:nth-child(2) { background: #8ec4ee; }.default i:nth-child(3) { background: #b6e4d7; }
.pixel i { box-shadow: 1px 2px #775834; }.pixel i:nth-child(1) { background: #f5be6f; }.pixel i:nth-child(2) { background: #77a665; }.pixel i:nth-child(3) { background: #b75f42; }
</style>
