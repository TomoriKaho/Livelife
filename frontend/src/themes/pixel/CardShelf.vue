<script setup lang="ts">
import { ref } from 'vue';
import icons from './art/icons.svg?no-inline';
import type { SampleCard } from './samples';

const props = defineProps<{ title: string; note?: string; cards: SampleCard[] }>();
const emit = defineEmits<{ select: [card: SampleCard] }>();
const rail = ref<HTMLElement>();
const active = ref(0);

function jump(index: number) {
  const item = rail.value?.children[index] as HTMLElement | undefined;
  if (item && rail.value) rail.value.scrollTo({ left: item.offsetLeft, behavior: 'auto' });
}

function sync() {
  const element = rail.value;
  if (!element) return;
  const limit = element.scrollWidth - element.clientWidth;
  active.value = limit > 0 && element.scrollLeft >= limit - 2 ? props.cards.length - 1
    : Array.from(element.children).reduce((nearest, child, index, children) =>
      Math.abs((child as HTMLElement).offsetLeft - element.scrollLeft) <
      Math.abs((children[nearest] as HTMLElement).offsetLeft - element.scrollLeft) ? index : nearest, 0);
}
</script>

<template>
  <section class="px-shelf" :aria-label="title">
    <h2 class="px-sign">{{ title }}</h2>
    <p v-if="note" class="px-subtitle">{{ note }}</p>
    <div ref="rail" class="px-rail" @scroll.passive="sync">
      <button v-for="card in cards" :key="card.id" class="px-card" :data-icon="card.icon" @click="emit('select', card)">
        <svg class="px-icon" aria-hidden="true" shape-rendering="crispEdges"><use :href="icons + '#' + card.icon"/></svg>
        <span class="px-card-copy">
          <small v-if="card.tag">{{ card.tag }}</small>
          <strong>{{ card.title }}</strong>
          <span>{{ card.meta }}</span>
        </span>
        <span aria-hidden="true">›</span>
      </button>
    </div>
    <div class="px-dots">
      <button v-for="(card, index) in cards" :key="card.id" :aria-label="'显示' + card.title" :aria-pressed="active === index" @click="jump(index)"></button>
    </div>
  </section>
</template>
