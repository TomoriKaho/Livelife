<script setup lang="ts">
import { ref } from 'vue';
import CardShelf from './CardShelf.vue';
import { events, places } from './samples';
import type { SampleCard } from './samples';
import campus from './art/campus.svg';
import lili from './art/lili.svg';
import './pixel.css';

const dialog = ref<HTMLDialogElement>();
const selection = ref({ title: '', detail: '', meta: '' });
const pins = [
  { card: places[0], left: 19, top: 42, color: '#c74c36' },
  { card: events[1], left: 75, top: 45, color: '#2e78a8' },
  { card: places[1], left: 81, top: 66, color: '#be7323' },
];

function openCard(card: Pick<SampleCard, 'title' | 'meta' | 'detail'>) {
  selection.value = card;
  dialog.value?.showModal();
}

function askLili() {
  openCard({ title: 'LiLi 的散步提案', meta: '示例路线 · 午后燕园', detail: '先去图书馆逛一圈，再走到湖边拍照。走累了，就在学生食堂歇歇脚。' });
}
</script>

<template>
  <main class="px-campus">
    <header class="px-map">
      <img class="px-terrain" :src="campus" alt="像素插画：绿树和石板路环绕燕园的红瓦建筑与湖泊">
      <div class="px-map-labels">
        <h1 class="px-sign">校园地图</h1><span class="px-location">◆ 燕园</span>
      </div>
      <button v-for="pin in pins" :key="pin.card.id" class="px-pin"
        :style="{ left: pin.left + '%', top: pin.top + '%', '--pin-color': pin.color }"
        :aria-label="'地图：' + pin.card.title" @click="openCard(pin.card)">
        <svg viewBox="0 0 18 24" aria-hidden="true" shape-rendering="crispEdges">
          <path fill="#654d3e" d="M7 0h5v1h3v2h2v3h1v7h-2v3h-2v3h-2v3h-2v2H8v-2H6v-3H4v-3H2v-3H0V6h1V3h2V1h4z"/>
          <path fill="#fff5d3" d="M6 2h7v1h2v3h1v6h-2v3h-2v3h-2v3H8v-3H6v-3H4v-3H2V6h1V4h3z"/>
          <path fill="var(--pin-color)" d="M6 4h6v1h2v6h-2v3h-2v3H8v-3H6v-3H4V6h2z"/>
          <path fill="#fff8db" d="M7 6h4v4H7z"/>
        </svg>
      </button>
    </header>
    <article class="px-paper">
      <div class="px-handle" aria-hidden="true"></div>
      <CardShelf title="附近建筑" note="步行可达的校园地点" :cards="places" @select="openCard"/>
      <a class="px-atlas-link" href="./floors/index.html">建筑图鉴 · 拆开第二教学楼 <span aria-hidden="true">→</span></a>
      <CardShelf title="附近活动" :cards="events" @select="openCard"/>
      <aside class="px-assistant">
        <div>
          <div class="px-speech"><strong>不知道去哪？</strong><span>让 LiLi 推荐路线与活动</span></div>
          <button class="px-sign px-ask" @click="askLili">问问小助手 →</button>
        </div>
        <img :src="lili" alt="蓝色气球小助手 LiLi">
      </aside>
      <footer>燕园漫游 <span>✦</span> 风格预览 · 示例数据</footer>
    </article>
    <dialog ref="dialog" class="px-dialog" aria-labelledby="px-detail-title">
      <small>燕园手记 ／ 示例</small>
      <h2 id="px-detail-title">{{ selection.title }}</h2>
      <b>{{ selection.meta }}</b>
      <p>{{ selection.detail }}</p>
      <form method="dialog"><button class="px-sign">返回地图</button></form>
    </dialog>
  </main>
</template>
