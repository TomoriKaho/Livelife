<script setup lang="ts">
import { computed } from 'vue';
import { buildingIndoor, indoorSources, resolveIndoorLocation, type IndoorRoom } from './indoor';

interface Activity { id: string; title: string | null; building: string | null; location: string;
  location_resolution?: { room?: string | null; floor?: string | null } | null }
const props = defineProps<{ building: { id: string; levels?: number | null }; floor: number; activities: Activity[]; selectedRoom?: string | null }>();
const emit = defineEmits<{ floor: [number]; activity: [Activity]; 'update:selectedRoom': [string | null] }>();
const interior = computed(() => buildingIndoor(props.building));
const activeFloor = computed(() => interior.value.floors.find(item => item.level === props.floor));
const sources = computed(() => indoorSources(interior.value));
const selectedRoom = computed(() => activeFloor.value?.rooms.some(room => room.id === props.selectedRoom) ? props.selectedRoom : null);
const scoped = computed(() => props.activities.filter(activity => activity.building === props.building.id)
  .map(activity => ({ activity, position: resolveIndoorLocation(props.building, activity.location_resolution) })));
const floorActivities = computed(() => scoped.value.filter(({ position }) => position.floor?.id === activeFloor.value?.id && position.floor
  && (!selectedRoom.value || position.room?.id === selectedRoom.value)));
const unplaced = computed(() => scoped.value.filter(({ position }) => !position.floor));
function roomCount(id: string) { return scoped.value.filter(({ position }) => position.room?.id === id).length; }
function toggleRoom(id: string) { emit('update:selectedRoom', selectedRoom.value === id ? null : id); }
function labelSize(room: IndoorRoom) {
  const width = Math.max(...room.polygon.map(point => point[0]!)) - Math.min(...room.polygon.map(point => point[0]!));
  return Math.max(14, Math.min(32, width * 0.5 / (room.label.length * 0.6)));
}
</script>

<template>
  <section class="indoor-explorer" aria-label="建筑室内信息" :data-detail="interior.detail">
    <p class="indoor-note">{{ interior.note }}</p>
    <div v-if="interior.floors.length" class="indoor-floors" role="tablist" aria-label="选择已登记楼层">
      <button v-for="item in interior.floors" :key="item.id" type="button" role="tab" :aria-selected="floor === item.level"
        :class="{ active: floor === item.level }" @click="emit('floor', item.level)">{{ item.label }}<small>{{ item.detail === 'room' ? '教室图' : '楼层' }}</small></button>
    </div>
    <p v-if="interior.floors.length && !activeFloor" class="plan-note">此活动暂无可确认的楼层位置，可选择已登记楼层查看资料。</p>
    <template v-if="activeFloor">
      <h3>{{ activeFloor.label }} · {{ activeFloor.detail === 'room' ? '教室位置参考' : '楼层活动' }}</h3>
      <template v-if="activeFloor.plan">
        <p class="plan-note">官方历史标识图转绘 · 相对位置参考；点击教室查看关联活动。</p>
        <p v-if="activeFloor.rooms.length > 10" class="plan-note">教室较多，可左右滑动参考图，或用下方编号选择教室。</p>
        <div class="indoor-plan-scroll" :class="{ dense: activeFloor.rooms.length > 10 }" tabindex="0" :aria-label="`${activeFloor.label}教室参考图滚动区域`">
        <svg class="indoor-plan" :viewBox="activeFloor.plan.viewBox.join(' ')" role="group" :aria-label="`${activeFloor.label}教室位置参考图`">
          <g v-for="room in activeFloor.rooms" :key="room.id" role="button" tabindex="0" :aria-label="`教室 ${room.label}，${roomCount(room.id)} 条关联活动`"
            :aria-pressed="selectedRoom === room.id" :class="{ chosen: selectedRoom === room.id, occupied: roomCount(room.id) > 0 }"
            @click="toggleRoom(room.id)" @keydown.enter.prevent="toggleRoom(room.id)" @keydown.space.prevent="toggleRoom(room.id)">
            <polygon :points="room.polygon.map(point => point.join(',')).join(' ')" />
            <text :x="room.labelPoint[0]" :y="room.labelPoint[1]" :style="{ fontSize: `${labelSize(room)}px` }">{{ room.label }}</text>
          </g>
        </svg>
        </div>
        <div class="room-options" aria-label="已录入教室">
          <button v-for="room in activeFloor.rooms" :key="room.id" type="button" :aria-pressed="selectedRoom === room.id" @click="toggleRoom(room.id)">{{ room.label }}<span v-if="roomCount(room.id)"> · {{ roomCount(room.id) }}</span></button>
        </div>
        <p class="plan-note">仅录入已核对的黄色教室区块；空白不代表走廊、空房或可通行区域。未核验现状，不用于室内导航。</p>
      </template>
      <p v-else class="plan-note">本层暂无已核对的房间平面，教室名称可在活动地点中查看。</p>
      <button v-if="selectedRoom" class="reset-room" type="button" @click="emit('update:selectedRoom', null)">显示本层全部活动</button>
      <button v-for="{ activity } in floorActivities" :key="activity.id" class="indoor-activity" type="button" @click="emit('activity', activity)"><strong>{{ activity.title || '未命名活动' }}</strong><span>{{ activity.location }}</span></button>
      <p v-if="!floorActivities.length" class="plan-note">当前查询中暂无可确认属于{{ selectedRoom ? '该教室' : '本层' }}的活动。此结果不代表教室空闲。</p>
    </template>
    <p v-if="unplaced.length" class="plan-note">{{ unplaced.length }} 条活动未能确认楼层，保留在上方建筑活动列表。</p>
    <details v-if="sources.length" class="indoor-sources"><summary>布局来源与核验范围</summary>
      <div v-for="source in sources" :key="source.id"><a :href="source.url" target="_blank" rel="noopener noreferrer">{{ source.publisher }} · {{ source.title }}</a><p>发布 {{ source.publishedAt }} · 资料核对 {{ source.checkedAt }}（非实地核验）</p><p>{{ source.scope }}</p></div>
    </details>
  </section>
</template>

<style scoped>
.indoor-explorer { margin: 14px 0; font-size: 12px; line-height: 1.7; min-width: 0; }
.indoor-note { color: #526574; }
.indoor-floors, .room-options { display: flex; flex-wrap: wrap; gap: 9px; margin: 12px 0; }
.indoor-floors button, .room-options button, .reset-room { border: 1px solid #647885; border-radius: 5px 8px 5px 7px; background: #fffdf7; padding: 7px 12px; min-height: 40px; }
.indoor-floors small { display: block; font-size: 9px; }
.indoor-floors .active, .room-options [aria-pressed="true"] { background: #c9e1f1; }
.indoor-plan-scroll { width: 100%; overflow-x: auto; overscroll-behavior-x: contain; border-radius: 9px; }
.indoor-plan { display: block; width: 100%; min-height: 150px; background: #f3eee2; border-radius: 9px; }
.indoor-plan-scroll.dense .indoor-plan { min-width: 850px; }
.indoor-plan polygon { fill: #f4d87d; stroke: #5a6467; stroke-width: 2; }
.indoor-plan text { fill: #20304b; text-anchor: middle; dominant-baseline: middle; pointer-events: none; }
.indoor-plan g { cursor: pointer; }
.indoor-plan .occupied polygon { fill: #a9d7e4; }
.indoor-plan .chosen polygon, .indoor-plan g:focus-visible polygon { fill: #92cda8; stroke: #20304b; stroke-width: 5; }
.plan-note, .indoor-sources { color: #63737b; font-size: 11px; }
.indoor-activity { display: grid; gap: 3px; width: 100%; text-align: left; padding: 12px; margin: 10px 0; border: 1px solid #a5b5bc; background: #fffaf0; border-radius: 7px; }
.indoor-activity strong, .indoor-activity span { overflow-wrap: anywhere; }
.indoor-sources { margin-top: 14px; }
.indoor-sources a { text-decoration: underline; overflow-wrap: anywhere; }
</style>
