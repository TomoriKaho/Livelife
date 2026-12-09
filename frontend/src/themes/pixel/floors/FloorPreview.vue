<script setup lang="ts">
import { computed, ref } from 'vue';
import Diorama from './Diorama.vue';
import campus from '../../../assets/maps/campus.json';
import { buildingIndoor, indoorSources } from '../../../pages/map/indoor';
import { polygon } from './model';
import './atlas.css';

const expanded = ref(true);
const building = campus.buildings.find(item => item.id === '240825557')!;
const interior = buildingIndoor(building);
const floors = interior.floors, sources = indoorSources(interior);
const activeFloor = ref(floors.find(floor => floor.level === 3) ?? floors[0]);
const roomId = ref('');
const activeRoom = computed(() => activeFloor.value.rooms.find(room => room.id === roomId.value));
const planBox = computed(() => {
  const points = activeFloor.value.rooms.flatMap(room => room.polygon);
  const horizontal = points.map(point => point[0]), vertical = points.map(point => point[1]);
  const left = Math.min(...horizontal), top = Math.min(...vertical);
  return [left - 22, top - 22, Math.max(...horizontal) - left + 44, Math.max(...vertical) - top + 44].join(' ');
});
function choose(level: number) {
  const next = floors.find(floor => floor.level === level);
  if (!next) return;
  if (next.id !== activeFloor.value.id) roomId.value = '';
  activeFloor.value = next;
  expanded.value = true;
}
function selectRoom(id: string) {
  roomId.value = roomId.value === id ? '' : id;
  expanded.value = true;
}
</script>

<template>
  <main class="floor-atlas">
    <nav><a href="../index.html">← 校园地图</a><span>燕园漫游 <i>✦</i> 建筑图鉴</span></nav>
    <header>
      <div><small>燕园建筑档案　/　NO. 02</small><h1>第二教学楼<span>李兆基楼</span></h1></div>
      <b class="atlas-stamp" aria-hidden="true">燕园<br>图鉴</b>
    </header>
    <div class="atlas-layout">
      <section class="atlas-plate" aria-label="建筑分层模型">
        <div class="atlas-legend"><span class="atlas-seal">建筑手记</span><span>{{ expanded ? '分层展开图' : '整栋外观图' }}</span></div>
        <Diorama :building="building" :level="activeFloor.level" :expanded="expanded" :room-id="roomId" @choose="choose" @expand="expanded = !expanded"/>
        <div class="atlas-controls">
          <div role="group" aria-label="建筑展示方式" class="atlas-switch">
            <button :aria-pressed="!expanded" @click="expanded = false">整栋</button>
            <button :aria-pressed="expanded" @click="expanded = true">分层</button>
          </div>
          <small>外观与层高为像素化示意</small>
        </div>
      </section>
      <section class="atlas-notes" aria-label="楼层手册">
        <small class="atlas-kicker">FIELD NOTES　/　楼层手册</small>
        <h2>选一层，看看里面</h2>
        <div class="atlas-tabs" role="group" aria-label="选择楼层">
          <button v-for="floor in floors" :key="floor.id" :aria-pressed="activeFloor.id === floor.id"
            :aria-label="'选择 ' + floor.label" @click="choose(floor.level)">{{ floor.label }}</button>
        </div>
        <div class="atlas-record">
          <div class="atlas-record-header"><b>{{ activeFloor.label }}</b><div><strong>教室分布</strong><small>本层收录 {{ activeFloor.rooms.length }} 间教室</small></div></div>
          <svg class="atlas-plan" :viewBox="planBox" role="img" :aria-label="activeFloor.label + ' 历史教室布局参考'">
            <g v-for="room in activeFloor.rooms" :key="room.id" :class="{ chosen: roomId === room.id }" @click="selectRoom(room.id)">
              <polygon :points="polygon(room.polygon)"/>
              <text :x="room.labelPoint[0]" :y="room.labelPoint[1]" text-anchor="middle" dominant-baseline="middle">{{ room.label }}</text>
            </g>
          </svg>
          <label>查看教室
            <select v-model="roomId" @change="expanded = true">
              <option value="">全部教室</option>
              <option v-for="room in activeFloor.rooms" :key="room.id" :value="room.id">{{ room.label }} 教室</option>
            </select>
          </label>
          <p aria-live="polite">{{ activeRoom ? activeRoom.label + ' 教室已在楼板和图纸中标出。' : '点选图上的教室，可在楼板上对照位置。' }}</p>
        </div>
        <p class="atlas-source">教室来自<template v-for="source in sources" :key="source.id"><a v-if="source.url" :href="source.url">{{ source.publisher }}的历史图</a><span v-else>{{ source.publisher }}的历史图</span></template>（2007），未实地复核。空白处表示未录入，不用于导航。</p>
      </section>
    </div>
    <footer><span>建筑轮廓：<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a></span><span>图版 02 / 燕园</span></footer>
  </main>
</template>
