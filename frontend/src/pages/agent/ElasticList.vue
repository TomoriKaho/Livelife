<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue';
import BScroll from '@better-scroll/core';
import MouseWheel from '@better-scroll/mouse-wheel';

BScroll.use(MouseWheel);
const viewport = ref(null), content = ref(null);
let scroll, observer, resizeFrame, motion;
const emit = defineEmits(['scroll-state']);

function isAtBottom() {
  if (!scroll || scroll.maxScrollY >= -2) return true;
  return scroll.y <= scroll.maxScrollY + 2;
}
function reportScrollState() { emit('scroll-state', isAtBottom()); }

function refresh() {
  if (!viewport.value || !content.value) return;
  // A one-pixel scroll range enables the same edge bounce for lists shorter than the viewport.
  content.value.style.minHeight = (viewport.value.clientHeight + 1) + 'px';
  scroll?.refresh();
}
function queueRefresh() {
  cancelAnimationFrame(resizeFrame);
  resizeFrame = requestAnimationFrame(refresh);
}
function createScroll() {
  scroll?.destroy();
  refresh();
  const reduced = motion.matches;
  scroll = new BScroll(viewport.value, {
    scrollY: true,
    scrollX: false,
    // Report while dragging and during momentum, before the next SSE update.
    probeType: 3,
    click: true,
    // Preserve native activation for links and disclosure summaries, including keyboard clicks.
    preventDefaultException: { tagName: /^(INPUT|TEXTAREA|BUTTON|SELECT|AUDIO|A|SUMMARY)$/ },
    disableMouse: false,
    disableTouch: false,
    bounce: { top: true, bottom: true, left: false, right: false },
    momentum: !reduced,
    bounceTime: reduced ? 0 : 800,
    swipeTime: reduced ? 0 : 2500,
    swipeBounceTime: reduced ? 0 : 500,
    mouseWheel: { easeTime: reduced ? 0 : 300 },
  });
  scroll.on('scroll', reportScrollState);
  scroll.on('scrollEnd', reportScrollState);
  reportScrollState();
}
function stop() {
  scroll?.stop();
  scroll?.resetPosition(motion?.matches ? 0 : 800);
}
function scrollToBottom(duration = motion?.matches ? 0 : 240) {
  if (!scroll) return;
  scroll.refresh();
  scroll.scrollTo(0, scroll.maxScrollY, duration);
  if (duration === 0) reportScrollState();
}
function keyboard(event) {
  if (event.target !== viewport.value || !scroll || event.ctrlKey || event.metaKey || event.altKey) return;
  const page = viewport.value.clientHeight * .85;
  const delta = { ArrowDown: -40, ArrowUp: 40, PageDown: -page, PageUp: page, ' ': event.shiftKey ? page : -page }[event.key];
  if (event.key !== 'Home' && event.key !== 'End' && delta == null) return;
  event.preventDefault();
  scroll.stop();
  // Vue may have rendered a delta before ResizeObserver refreshed the range.
  refresh();
  const target = event.key === 'Home' ? 0 : event.key === 'End' ? scroll.maxScrollY : scroll.y + delta;
  const duration = motion.matches ? 0 : 180;
  scroll.scrollTo(0, Math.max(scroll.maxScrollY, Math.min(0, target)), duration);
  if (duration === 0) reportScrollState();
}
function focusItem(event) {
  if (!scroll || event.target === viewport.value) return;
  const box = viewport.value.getBoundingClientRect(), item = event.target.getBoundingClientRect();
  const correction = item.top < box.top ? box.top - item.top : item.bottom > box.bottom ? box.bottom - item.bottom : 0;
  if (correction) scroll.scrollTo(0, Math.max(scroll.maxScrollY, Math.min(0, scroll.y + correction)), 0);
}
function nativeScroll() {
  if (!viewport.value) return;
  // Focus navigation may scroll an overflow:hidden wrapper; keep a single scroll position.
  const delta = viewport.value.scrollTop;
  if (!delta || !scroll) return;
  viewport.value.scrollTop = 0;
  scroll.scrollTo(0, Math.max(scroll.maxScrollY, Math.min(0, scroll.y - delta)), 0);
  reportScrollState();
}
onMounted(() => {
  motion = window.matchMedia('(prefers-reduced-motion: reduce)');
  createScroll();
  observer = new ResizeObserver(queueRefresh);
  observer.observe(viewport.value);
  observer.observe(content.value);
  motion.addEventListener('change', createScroll);
});
onBeforeUnmount(() => {
  cancelAnimationFrame(resizeFrame);
  observer?.disconnect();
  motion?.removeEventListener('change', createScroll);
  scroll?.destroy();
});
defineExpose({ stop, refresh, scrollToBottom });
</script>

<template>
  <div ref="viewport" class="elastic-list" tabindex="0" @keydown="keyboard" @focusin="focusItem" @scroll="nativeScroll">
    <div ref="content" class="elastic-list-content"><slot /></div>
  </div>
</template>

<style scoped>
.elastic-list { position: relative; min-height: 0; overflow: hidden; overscroll-behavior: none; touch-action: pan-x pinch-zoom; scrollbar-width: none; }
.elastic-list::-webkit-scrollbar { display: none; }
.elastic-list-content { display: flow-root; }
</style>
