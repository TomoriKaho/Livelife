<script setup lang="ts">
import { computed } from 'vue';
import { buildingIndoor, indoorSources, resolveIndoorLocation, type IndoorRoom } from './indoor';

interface Activity { id: string; title: string | null; building: string | null; location: string;
  location_resolution?: { room?: string | null; floor?: string | null } | null }
const props = defineProps<{ building: { id: string; levels?: number | null }; floor: number; activities: Activity[]; selectedRoom?: string | null }>();
const emit = defineEmits<{ floor: [number]; activity: [Activity]; building: [string]; 'update:selectedRoom': [string | null] }>();
const interior = computed(() => buildingIndoor(props.building));
const roomTerm = computed(() => interior.value.roomTerm || '教室');
const activeFloor = computed(() => interior.value.floors.find(item => item.level === props.floor));
const sources = computed(() => indoorSources(interior.value));
const selectedRoom = computed(() => activeFloor.value?.rooms.some(room => room.id === props.selectedRoom) ? props.selectedRoom : null);
const selectedSpace = computed(() => activeFloor.value?.rooms.find(room => room.id === selectedRoom.value));
const densePlan = computed(() => !!activeFloor.value?.plan?.displayMinWidth || (activeFloor.value?.rooms.length || 0) > 10);
const scoped = computed(() => props.activities.filter(activity => activity.building === props.building.id)
  .map(activity => ({ activity, position: resolveIndoorLocation(props.building, activity.location_resolution) })));
const floorActivities = computed(() => scoped.value.filter(({ position }) => position.floor?.id === activeFloor.value?.id && position.floor
  && (!selectedRoom.value || position.room?.id === selectedRoom.value)));
const unplaced = computed(() => scoped.value.filter(({ position }) => !position.floor));
function roomCount(id: string) { return scoped.value.filter(({ position }) => position.room?.id === id).length; }
function toggleRoom(id: string) { emit('update:selectedRoom', selectedRoom.value === id ? null : id); }
function labelLines(room: IndoorRoom) {
  if (!/[^\x00-\xff]/.test(room.label) || room.label.length <= 3) return [room.label];
  const midpoint = Math.ceil(room.label.length / 2);
  return [room.label.slice(0, midpoint), room.label.slice(midpoint)];
}
function labelSize(room: IndoorRoom) {
  const width = Math.max(...room.polygon.map(point => point[0]!)) - Math.min(...room.polygon.map(point => point[0]!));
  const units = Math.max(...labelLines(room).map(line => [...line].reduce((sum, char) => sum + (/[^\x00-\xff]/.test(char) ? 1 : 0.6), 0)));
  return Math.max(14, Math.min(32, width * 0.5 / units));
}
</script>

<template>
  <section class="indoor-explorer" aria-label="建筑室内信息" :data-detail="interior.detail">
    <p class="indoor-note">{{ interior.note }}</p>
    <div v-if="interior.connectedBuildings?.length" class="room-options" aria-label="连接楼翼">
      <button v-for="link in interior.connectedBuildings" :key="link.buildingId" type="button" @click="emit('building', link.buildingId)">连接楼翼：{{ link.label }} ↗</button>
    </div>
    <div v-if="interior.floors.length" class="indoor-floors" role="tablist" aria-label="选择已登记楼层">
      <button v-for="item in interior.floors" :key="item.id" type="button" role="tab" :aria-selected="floor === item.level"
        :class="{ active: floor === item.level }" @click="emit('floor', item.level)">{{ item.label }}<small>{{ item.detail === 'room' ? `${roomTerm}图` : '楼层' }}</small></button>
    </div>
    <p v-if="interior.floors.length && !activeFloor" class="plan-note">此活动暂无可确认的楼层位置，可选择已登记楼层查看资料。</p>
    <template v-if="activeFloor">
      <h3>{{ activeFloor.label }} · {{ activeFloor.detail === 'room' ? `${roomTerm}位置参考` : '楼层活动' }}</h3>
      <template v-if="activeFloor.plan">
        <p class="plan-note">{{ activeFloor.plan.caption || '官方历史标识图转绘 · 相对位置参考；点击教室查看关联活动。' }}</p>
        <p v-if="densePlan" class="plan-note">可左右滑动参考图，或用下方列表选择{{ roomTerm }}。</p>
        <div class="indoor-plan-scroll" :class="{ dense: densePlan }" :style="{ '--plan-min-width': `${activeFloor.plan.displayMinWidth || 850}px` }" tabindex="0" :aria-label="`${activeFloor.label}${roomTerm}参考图滚动区域`">
        <svg class="indoor-plan" :viewBox="activeFloor.plan.viewBox.join(' ')" role="group" :aria-label="`${activeFloor.label}${roomTerm}位置参考图`">
          <g v-for="(feature, index) in activeFloor.features" :key="`feature-${index}`" class="plan-feature" :class="feature.kind" aria-hidden="true">
            <polygon :points="feature.polygon.map(point => point.join(',')).join(' ')" />
            <text :x="feature.labelPoint[0]" :y="feature.labelPoint[1]">{{ feature.label }}</text>
          </g>
          <g v-for="room in activeFloor.rooms" :key="room.id" role="button" tabindex="0" :aria-label="`${roomTerm} ${room.label}${room.name ? ` · ${room.zone} ${room.name}` : ''}，${roomCount(room.id)} 条关联活动`"
            :aria-pressed="selectedRoom === room.id" :class="{ chosen: selectedRoom === room.id, occupied: roomCount(room.id) > 0 }"
            @click="toggleRoom(room.id)" @keydown.enter.prevent="toggleRoom(room.id)" @keydown.space.prevent="toggleRoom(room.id)">
            <polygon :points="room.polygon.map(point => point.join(',')).join(' ')" />
            <text :x="room.labelPoint[0]" :y="room.labelPoint[1]" :style="{ fontSize: `${labelSize(room)}px` }"><tspan v-for="(line, index) in labelLines(room)" :key="index" :x="room.labelPoint[0]" :dy="index ? '1.2em' : labelLines(room).length > 1 ? '-0.6em' : '0'">{{ line }}</tspan></text>
          </g>
        </svg>
        </div>
        <div class="room-options" :aria-label="`已录入${roomTerm}`">
          <button v-for="room in activeFloor.rooms" :key="room.id" type="button" :aria-pressed="selectedRoom === room.id" @click="toggleRoom(room.id)">{{ room.label }}<small v-if="room.name">{{ room.zone }} · {{ room.name }}</small><span v-if="roomCount(room.id)"> · {{ roomCount(room.id) }}</span></button>
        </div>
        <p class="plan-note">{{ activeFloor.plan.coverageNote || '仅录入已核对的黄色教室区块；空白不代表走廊、空房或可通行区域。未核验现状，不用于室内导航。' }}</p>
      </template>
      <p v-else class="plan-note">本层暂无已核对的房间平面，{{ roomTerm }}名称可在活动地点中查看。</p>
      <p v-if="selectedSpace?.name" class="selected-space">{{ selectedSpace.zone }} · {{ selectedSpace.label }} · {{ selectedSpace.name }}</p>
      <button v-if="selectedRoom" class="reset-room" type="button" @click="emit('update:selectedRoom', null)">显示本层全部活动</button>
      <button v-for="{ activity } in floorActivities" :key="activity.id" class="indoor-activity" type="button" @click="emit('activity', activity)"><strong>{{ activity.title || '未命名活动' }}</strong><span>{{ activity.location }}</span></button>
      <p v-if="!floorActivities.length" class="plan-note">当前查询中暂无可确认属于{{ selectedRoom ? `该${roomTerm}` : '本层' }}的活动。此结果不代表{{ roomTerm }}空闲。</p>
    </template>
    <p v-if="unplaced.length" class="plan-note">{{ unplaced.length }} 条活动未能确认楼层，保留在上方建筑活动列表。</p>
    <details v-if="sources.length" class="indoor-sources"><summary>布局来源与核验范围</summary>
      <div v-for="source in sources" :key="source.id"><a v-if="source.url" :href="source.url" target="_blank" rel="noopener noreferrer">{{ source.publisher }} · {{ source.title }}</a><span v-else>{{ source.publisher }} · {{ source.title }}</span><p>{{ source.publishedAt ? `发布 ${source.publishedAt}` : '资料未标注发布日期' }} · 资料核对 {{ source.checkedAt }}（非实地核验）</p><p>{{ source.scope }}</p></div>
    </details>
  </section>
</template>

<style scoped>
.indoor-explorer { margin: 14px 0; font-size: 12px; line-height: 1.7; min-width: 0; }
.indoor-note { color: #526574; }
.indoor-floors, .room-options { display: flex; flex-wrap: wrap; gap: 9px; margin: 12px 0; }
.indoor-floors button, .room-options button, .reset-room { border: 1px solid #647885; border-radius: 5px 8px 5px 7px; background: #fffdf7; padding: 7px 12px; min-height: 40px; }
.indoor-floors small { display: block; font-size: 9px; }
.room-options small { display: block; max-width: 220px; font-size: 11px; overflow-wrap: anywhere; }
.selected-space { color: #20304b; }
.indoor-floors .active, .room-options [aria-pressed="true"] { background: #c9e1f1; }
.indoor-plan-scroll { width: 100%; overflow-x: auto; overscroll-behavior-x: contain; border-radius: 9px; }
.indoor-plan { display: block; width: 100%; min-height: 150px; background: #f3eee2; border-radius: 9px; }
.indoor-plan-scroll.dense .indoor-plan { min-width: var(--plan-min-width, 850px); }
.indoor-plan polygon { fill: #f4d87d; stroke: #5a6467; stroke-width: 2; }
.indoor-plan text { fill: #20304b; text-anchor: middle; dominant-baseline: middle; pointer-events: none; }
.indoor-plan g { cursor: pointer; }
.indoor-plan .plan-feature { pointer-events: none; cursor: default; }
.indoor-plan .plan-feature polygon { fill: #e2e8e8; stroke: #8b999e; stroke-width: 1; }
.indoor-plan .plan-feature text { font-size: 18px; fill: #526574; }
.indoor-plan .courtyard polygon { fill: #e5eddc; stroke-dasharray: 5 4; }
.indoor-plan .occupied polygon { fill: #a9d7e4; }
.indoor-plan .chosen polygon, .indoor-plan g:focus-visible polygon { fill: #92cda8; stroke: #20304b; stroke-width: 5; }
.plan-note, .indoor-sources { color: #63737b; font-size: 11px; }
.indoor-activity { display: grid; gap: 3px; width: 100%; text-align: left; padding: 12px; margin: 10px 0; border: 1px solid #a5b5bc; background: #fffaf0; border-radius: 7px; }
.indoor-activity strong, .indoor-activity span { overflow-wrap: anywhere; }
.indoor-sources { margin-top: 14px; }
.indoor-sources a { text-decoration: underline; overflow-wrap: anywhere; }
</style>
