<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue';
import campus from '../../../assets/maps/campus.json';
import { demoLocation } from '../../../pages/map/demo.js';
import { center, constrainToBoundary } from '../../../pages/map/geometry.mjs';
import { accuracyRadius } from '../../../pages/map/device-location.mjs';
import { initialPlanScale, planAnchor, worldToPlan, planToWorld, zoomPlan, panPlan, pinchPlan, pickPlanBuilding, planBounds, planScaleBar } from '../../../pages/map/plan-view.mjs';
import { drawTerrain } from './terrain';

type View = { center: number[]; scale: number };
const props = defineProps<{
  selected?: string | null; focusPoint?: number[] | null; focusInset: number;
  startingView?: View | null; deviceLocation?: { point: number[]; accuracy: number; heading?: number } | null;
  activities?: { building?: string | null }[];
}>();
const emit = defineEmits<{ select: [id: string | null] }>();
const host = ref<HTMLElement>();
const canvas = ref<HTMLCanvasElement>();
const size = shallowRef({ width: 0, height: 0 });
const view = shallowRef<View>({ center: [...demoLocation], scale: .54 });
const anchor = computed(() => planAnchor(size.value.width, size.value.height, props.focusInset));
const scaleBar = computed(() => planScaleBar(view.value.scale));
const buildings = campus.buildings.filter(item => item.name).map(item => ({ id: item.id, name: item.name.split('（')[0], point: center(item.points) }));
const landmarks = new Set(['240825557','188711087','r3249649','240825562','226704254','445016209']);
const labels = computed(() => {
  const counts = new Map<string, number>();
  for (const activity of props.activities || []) if (activity.building) counts.set(activity.building, (counts.get(activity.building) || 0) + 1);
  const rank = (id: string) => id === props.selected ? 0 : counts.has(id) ? 1 : landmarks.has(id) ? 2 : 3;
  const result: { id: string; name: string; left: number; top: number; count: number }[] = [];
  for (const building of buildings.filter(item => rank(item.id) < 3 || view.value.scale > 1.05).sort((first, second) => rank(first.id) - rank(second.id))) {
    const [left, top] = worldToPlan(building.point, view.value, anchor.value);
    if (left < 49 || left > size.value.width - 65 || top < 84 || top > size.value.height - props.focusInset - 32) continue;
    if (result.some(label => Math.abs(label.left - left) < 108 && Math.abs(label.top - top) < 32)) continue;
    result.push({ ...building, left, top, count: counts.get(building.id) || 0 });
    if (result.length >= 12) break;
  }
  return result;
});
let observer: ResizeObserver | undefined;
let frame = 0;
function schedule() { if (!frame) frame = requestAnimationFrame(draw); }
function draw() {
  frame = 0;
  const ctx = canvas.value?.getContext('2d');
  const { width, height } = size.value;
  if (!ctx || !width || !height) return;
  ctx.imageSmoothingEnabled = false;
  const current = view.value, origin = anchor.value;
  const [left, top] = planToWorld([0, 0], current, origin);
  const [right, bottom] = planToWorld([width, height], current, origin);
  ctx.setTransform(ctx.canvas.width / width, 0, 0, ctx.canvas.height / height, 0, 0);
  ctx.save(); ctx.translate(origin[0], origin[1]); ctx.scale(current.scale, current.scale); ctx.translate(-current.center[0], -current.center[1]);
  drawTerrain(ctx, { left, right, top, bottom }, current.scale, props.selected);
  ctx.restore();
  if (props.deviceLocation) {
    const location = props.deviceLocation, [east, south] = worldToPlan(location.point, current, origin);
    ctx.save(); ctx.translate(east, south);
    ctx.beginPath(); ctx.arc(0, 0, accuracyRadius(location.accuracy) * current.scale, 0, Math.PI * 2);
    ctx.fillStyle = '#419de644'; ctx.fill();
    if (Number.isFinite(location.heading)) {
      ctx.rotate(location.heading! * Math.PI / 180);
      ctx.beginPath(); ctx.moveTo(0,-16); ctx.lineTo(-6,-5); ctx.lineTo(6,-5); ctx.closePath();
      ctx.fillStyle = '#285883'; ctx.fill();
    }
    ctx.fillStyle = '#fff9dc'; ctx.fillRect(-5,-5,10,10); ctx.fillStyle = '#277ab6'; ctx.fillRect(-3,-3,6,6); ctx.restore();
  }
}
function move(point: number[], scale = view.value.scale) {
  view.value = { center: constrainToBoundary(point, campus.boundary), scale };
}
function zoom(ratio: number, point = anchor.value) { view.value = zoomPlan(view.value, view.value.scale / ratio, point, anchor.value, campus.boundary); }
function locate(point = props.deviceLocation?.point || demoLocation) { move(point, initialPlanScale(size.value.width)); }
function focusBuilding() {
  const item = campus.buildings.find(building => building.id === props.selected);
  if (!item) return;
  const box = planBounds(item.points);
  const available = Math.max(130, size.value.height - props.focusInset - 150);
  move(center(item.points), Math.max(initialPlanScale(size.value.width), Math.min(1.6,
    size.value.width * .6 / Math.max(30, box.right - box.left), available * .55 / Math.max(30, box.bottom - box.top))));
}
defineExpose({ zoom, locate, getView: () => ({ center: [...view.value.center], scale: view.value.scale }) });

const pointers = new Map<number, number[]>();
let tap: number[] | null = null;
function position(event: MouseEvent) {
  const box = canvas.value!.getBoundingClientRect();
  return [event.clientX - box.left, event.clientY - box.top];
}
function down(event: PointerEvent) {
  if (event.button !== 0) return;
  const point = position(event);
  pointers.set(event.pointerId, point); tap = pointers.size === 1 ? point : null;
  canvas.value?.setPointerCapture(event.pointerId);
}
function drag(event: PointerEvent) {
  const last = pointers.get(event.pointerId);
  if (!last) return;
  const before = [...pointers.values()], point = position(event);
  pointers.set(event.pointerId, point);
  if (pointers.size === 1) {
    if (tap && Math.hypot(point[0] - tap[0], point[1] - tap[1]) > 5) tap = null;
    view.value = panPlan(view.value, [point[0] - last[0], point[1] - last[1]], campus.boundary);
  } else if (pointers.size === 2) view.value = pinchPlan(view.value, before, [...pointers.values()], anchor.value, campus.boundary);
}
function up(event: PointerEvent) {
  if (!pointers.delete(event.pointerId)) return;
  if (tap && !pointers.size && event.type === 'pointerup') {
    const id = pickPlanBuilding(planToWorld(position(event), view.value, anchor.value), campus.buildings);
    if (id) emit('select', id === props.selected ? null : id);
  }
  tap = null;
}
function keyboard(event: KeyboardEvent) {
  const deltas: Record<string, number[]> = { ArrowLeft: [45,0], ArrowRight: [-45,0], ArrowUp: [0,45], ArrowDown: [0,-45] };
  if (deltas[event.key]) { event.preventDefault(); view.value = panPlan(view.value, deltas[event.key], campus.boundary); }
  else if (['+', '=', '-'].includes(event.key)) { event.preventDefault(); zoom(event.key === '-' ? 1.25 : .8); }
}
function resize() {
  if (!host.value || !canvas.value) return;
  const width = host.value.clientWidth, height = host.value.clientHeight;
  size.value = { width, height };
  canvas.value.width = Math.max(1, Math.round(width * .85)); canvas.value.height = Math.max(1, Math.round(height * .85)); schedule();
}
watch(() => props.selected, focusBuilding);
watch(() => props.focusPoint, point => { if (point) move(point); });
watch([view, anchor, () => props.deviceLocation, () => props.selected], schedule);
onMounted(() => {
  resize();
  if (props.startingView) view.value = { ...props.startingView, center: [...props.startingView.center] };
  else { locate(); if (props.selected) focusBuilding(); else if (props.focusPoint) move(props.focusPoint); }
  observer = new ResizeObserver(resize); observer.observe(host.value!);
});
onBeforeUnmount(() => { observer?.disconnect(); cancelAnimationFrame(frame); pointers.clear(); });
</script>

<template>
  <div ref="host" class="pixel-plan" tabindex="0" aria-label="燕园像素地图，上北下南，可用方向键平移、加减键缩放" @keydown.self="keyboard">
    <canvas ref="canvas" role="img" aria-label="北京大学燕园二维像素地图" @pointerdown="down" @pointermove="drag" @pointerup="up" @pointercancel="up"
      @wheel.prevent="zoom(Math.exp(Math.max(-150, Math.min(150, $event.deltaY)) * .0035), position($event))"></canvas>
    <button v-for="label in labels" :key="label.id" class="pixel-map-label" :style="{left: label.left+'px', top: label.top+'px'}" type="button"
      :aria-pressed="selected === label.id" @click="emit('select', selected === label.id ? null : label.id)">{{ label.name }} <b v-if="label.count">{{ label.count }}</b></button>
    <span class="pixel-north">▲ 北</span>
    <span class="pixel-scale" :style="{ bottom: focusInset + 53 + 'px', width: scaleBar.pixels + 'px' }">{{ scaleBar.meters }}米</span>
  </div>
</template>

<style scoped>
.pixel-plan { position:absolute; inset:0; overflow:hidden; background:#c0ce80; }
canvas { display:block; width:100%; height:100%; touch-action:none; image-rendering:pixelated; cursor:grab; }
.pixel-map-label { position:absolute; transform:translate(-50%,-100%); padding:3px 5px; max-width:108px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-size:11px; font-weight:700; background:#fff0c7; border:2px solid #7d5b38; box-shadow:1px 2px #907244; }
.pixel-map-label[aria-pressed=true] { background:#c8e2ac; border-color:#295c42; }
.pixel-map-label b { color:#914425; }.pixel-north,.pixel-scale { position:absolute; left:14px; font-size:11px; font-weight:700; color:#334939; background:#fff4cedd; pointer-events:none; }
.pixel-north { top:134px; padding:2px 5px; }.pixel-scale { border-bottom:2px solid #435343; text-align:center; }
</style>
