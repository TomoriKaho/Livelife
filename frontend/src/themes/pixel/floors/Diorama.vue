<script setup lang="ts">
import { deck, facades, models } from './model';

const props = defineProps<{ expanded: boolean; level: number; roomId: string }>();
const emit = defineEmits<{ choose: [level: number]; expand: [] }>();
function lift(level: number) {
  return (level - 1) * (props.expanded ? 32 : 11) + (props.expanded && level > props.level ? 12 : 0);
}
</script>

<template>
  <svg viewBox="0 0 348 302" class="diorama" aria-label="第二教学楼像素剖层示意，可用楼层按钮选择同一楼板">
    <defs>
      <pattern id="atlas-grass" patternUnits="userSpaceOnUse" width="12" height="10">
        <path fill="#9db86c" d="M0 0h12v10H0z"/><path fill="#b1c883" d="M2 2h3v1H2zM8 7h2v1H8z"/>
      </pattern>
      <pattern id="atlas-roof" patternUnits="userSpaceOnUse" width="10" height="6" patternTransform="matrix(1 .22 -.7 .8 0 0)">
        <rect width="10" height="6" fill="#bc623f"/><path fill="#d9824c" d="M0 0h10v2H0z"/>
        <path fill="#904932" d="M0 5h10v1H0zM2 2h1v3H2z"/>
      </pattern>
      <pattern id="atlas-wood" width="9" height="5" patternUnits="userSpaceOnUse" patternTransform="skewY(13)">
        <rect width="9" height="5" fill="#e2bf87"/><path fill="#d0a771" d="M0 4h9v1H0zM3 0h1v4H3z"/>
      </pattern>
      <g id="atlas-tree">
        <path fill="#718858" d="M1 25h19v3H1z"/><path fill="#704d36" d="M9 12h4v14H9z"/>
        <path fill="#305b43" d="M7 0h6v2h3v3h2v5h2v7h-3v3h-4v2H6v-2H3v-3H1v-7h2V6h2V3h2z"/>
        <path fill="#56874d" d="M7 3h6v2h3v5h2v4h-3v3h-4v2H7v-3H4v-6h2V6h1z"/>
        <path fill="#8bae58" d="M8 3h4v3h-2v3H7v4H4v-3h1V7h3z"/>
      </g>
      <g id="atlas-daisy"><path fill="#648453" d="M0 2h2v3H0z"/><path fill="#fff0ae" d="M-1 0h4v2h-4z"/></g>
    </defs>
    <g shape-rendering="crispEdges" stroke-linejoin="round">
      <g fill="none" stroke="#aac0a0" opacity=".55">
        <path d="m9 226 194 48 132-62M9 237l194 48 132-62M15 249l188 46 132-62" stroke-dasharray="3 4"/>
      </g>
      <path fill="#8d9d74" opacity=".38" d="m22 256 92-50 216 45-100 46z"/>
      <path fill="#94734e" stroke="#695a42" d="m19 245 93-52 215 45v8l-100 49-208-43z"/>
      <path fill="#bac781" d="m19 245 93-52 215 45-100 49z"/>
      <path fill="url(#atlas-grass)" d="m24 244 90-48 207 43-95 44z"/>
      <path fill="#f0dba8" stroke="#c2ac78" d="m48 242 85-39 152 31-30 16-5-2 23-13-140-28-78 37 88 18-7 4z"/>
      <use href="#atlas-tree" x="34" y="218"/><use href="#atlas-tree" x="52" y="216"/><use href="#atlas-tree" x="284" y="211"/>
      <use href="#atlas-daisy" x="49" y="246"/><use href="#atlas-daisy" x="59" y="249"/><use href="#atlas-daisy" x="242" y="274"/>
      <polygon :points="deck" fill="#657650" transform="translate(4 13)"/>
      <g v-for="model in models" :key="model.floor.id" class="atlas-slice"
        :style="{ transform: 'translateY(-' + lift(model.floor.level) + 'px)' }"
        :data-floor="model.floor.level" @click="emit('choose', model.floor.level)">
        <polygon :points="deck" fill="url(#atlas-wood)" stroke="#684d36"/>
        <polygon v-for="room in model.rooms" :key="room.id" :points="room.shape"
          :fill="room.id === roomId ? '#00826c' : model.floor.level === level ? '#f3cd7d' : '#f0dcac'"
          :stroke="room.id === roomId ? '#114f3a' : '#9b7950'" stroke-width=".8"/>
        <g v-for="(face, index) in facades" :key="index">
          <polygon :points="face.wall" :fill="face.light ? '#dab785' : '#c19868'" stroke="#725b40" stroke-width=".7"/>
          <g v-for="(window, index) in face.windows" :key="index">
            <polygon :points="window.frame" fill="#5e5947"/><polygon :points="window.glass" fill="#99c4bb"/>
          </g>
          <polygon :points="face.sill" :fill="expanded && model.floor.level === level ? '#2b8068' : '#9a744e'"/>
        </g>
        <polygon v-if="expanded && model.floor.level === level" :points="deck" fill="none" stroke="#156a55" stroke-width="2"/>
      </g>
      <g class="atlas-slice" :style="{transform: 'translateY(-' + (expanded ? lift(models.length + 1) : lift(models.length) + 4) + 'px)'}" @click="emit('expand')">
        <polygon :points="deck" transform="translate(0 4)" fill="#774530" stroke="#604833"/>
        <polygon :points="deck" fill="url(#atlas-roof)" stroke="#784930" stroke-width="2"/>
        <path d="M93 254l55-29 126 26-9 5-102-20-45 23z" fill="#783c31" opacity=".38"/>
        <path d="m93 253 55-29 126 26" stroke="#864c37" stroke-width="3" fill="none"/>
        <path d="m93 251 55-29 126 26" stroke="#f3ad69" stroke-width="2" fill="none"/>
        <path d="m188 231 4-3 10 2-4 3z" fill="#b4d1c2" stroke="#744c38"/>
        <path d="m204 234 4-3 10 2-4 3z" fill="#b4d1c2" stroke="#744c38"/>
      </g>
      <use href="#atlas-tree" x="195" y="250"/><use href="#atlas-tree" x="210" y="256"/>
      <use href="#atlas-daisy" x="171" y="271"/><use href="#atlas-daisy" x="180" y="274"/>
    </g>
    <g v-if="expanded" v-for="model in models" :key="model.floor.id" class="atlas-slice atlas-badge"
      :style="{transform: 'translateY(-' + lift(model.floor.level) + 'px)'}"
      @click="emit('choose', model.floor.level)" aria-hidden="true">
      <rect x="273" y="233" width="60" height="25" fill="transparent"/>
      <path d="M270 250h24l5-4h5" fill="none" stroke="#677454" stroke-dasharray="2 2"/>
      <rect x="303" y="238" width="26" height="15" rx="2" :fill="model.floor.level === level ? '#2b6853' : '#fff2cd'" stroke="#60734f"/>
      <text x="316" y="249" text-anchor="middle" :fill="model.floor.level === level ? '#fff8d9' : '#425941'" font-size="10" font-family="monospace" font-weight="bold">{{ model.floor.label }}</text>
    </g>
  </svg>
</template>

<style scoped>
.diorama { display: block; width: 100%; }
.atlas-slice { transition: transform .55s cubic-bezier(.22,.72,.25,1); cursor: pointer; }
@media (prefers-reduced-motion: reduce) { .atlas-slice { transition: none; } }
</style>
