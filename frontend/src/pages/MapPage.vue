<script>
export const pageMeta = { key: 'map', id: 'D-02', title: '活动地图', placeholder: '地图主页', label: 'MAP', eyebrow: 'EXPLORE THE CAMPUS', icon: 'map', accent: 'blue', nav: 'map', back: false, immersive: true, heading: false };
</script>

<script setup>
import { registerBackHandler } from '../platform/android-navigation';
import { computed, defineAsyncComponent, nextTick, onMounted, onBeforeUnmount, ref, watch } from 'vue';
import { sessionShuffle } from '../data/session-style';
import { RouterLink, useRoute, onBeforeRouteLeave } from 'vue-router';
import { mapBrowseContext } from './map/browse-context';
import FavoriteButton from '../components/FavoriteButton.vue';
import { isInformationId } from '../api/favorites';
import { activityLabels, activityDetailRoute, activityMapSummary, fetchActivity } from '../api/activities';
import { timeLabel } from './calendar/time';
import AppIcon from '../components/AppIcon.vue';
import ActivityDrawer from './map/ActivityDrawer.vue';
import IndoorExplorer from './map/IndoorExplorer.vue';
import { buildingIndoor, resolveIndoorLocation } from './map/indoor';
import OsmAttribution from './map/OsmAttribution.vue';
import mascot from '../assets/mascot.png';
import campus from '../assets/maps/campus.json';
import { isMapAttributionVisible } from './map/map-drawer-layout.mjs';
import { activities, categories, venues } from './map/demo.js';
import { useNearbyActivities } from './map/useNearbyActivities';
import { isWithinCampusLocationRange, normalizeHeading, orientationHeading, orientationSensorHeading, preserveHeading, toDeviceMapLocation } from './map/device-location.mjs';
import { currentLocation, locationTrackingState, refreshCurrentLocation, restartLocationTracking } from '../platform/location-tracker';
import { watchAndroidDeviceHeading } from '../platform/device-heading';
import { profileFor } from './map/model-profiles.mjs';
const CampusScene = defineAsyncComponent(() => import('./map/CampusScene.vue'));
const CampusPlan = defineAsyncComponent(() => import('./map/CampusPlan.vue'));
const route = useRoute(), focusPoint = ref(null), routedActivity = ref(null);
const restoredBrowse = mapBrowseContext.take(window.history.state?.position);
const mode = ref('3d'), search = ref(''), selected = ref(null), floor = ref(2), scene = ref(null), detail = ref(null);
const selectedRoom = ref(null);
watch([selected, floor], () => { selectedRoom.value = null; }, { flush: 'sync' });
function selectFloor(value) { floor.value = value; selectedRoom.value = null; }
function selectRoom(id) {
  const building = campus.buildings.find(item => item.id === selected.value);
  const target = building && buildingIndoor(building).floors.find(item => item.rooms.some(room => room.id === id));
  if (target) floor.value = target.level;
  selectedRoom.value = target ? id : null;
}
const deviceLocation = ref(null), outsideCampus = ref(false);
const liveDetail = ref(null);
const favoriteRouteError = ref('');
const favoriteRouteLoading = ref(false);
const requestedActivityId = ref(null);
let favoriteRouteGeneration = 0;
let routeController = null;
const { items: matchedActivities, buildings: nearbyBuildings, radius, keyword, today, state: activityState, message: activityMessage, retry: refreshActivities } = useNearbyActivities();
const nearbyActivities = matchedActivities;
const drawer = ref(null), mapFocusInset = ref(180), drawerOcclusion = ref(180), drawerExpandedHeight = ref(540);
const mapAttributionVisible = computed(() => isMapAttributionVisible(drawerOcclusion.value, drawerExpandedHeight.value));
function onDrawerLayout({ occlusionHeight, expandedHeight }) {
  drawerOcclusion.value = occlusionHeight;
  drawerExpandedHeight.value = expandedHeight;
}
const planView = ref(null), sceneView = ref(null);
let drawerBeforeSelection = null, latestOrientation = null, latestNativeHeading = null, latestWebSensorHeading = null, deviceHeadingFrame = 0;
let stopNativeHeading = null, headingListenerGeneration = 0;
let centerAfterNextLocation = false;
let centeredOnDevice = false;
let webOrientationSensor = null;

const campusActivities = activities.filter(item => item.building);
const currentLiveActivities = computed(() => matchedActivities.value.filter(item => item.building === selected.value));
const currentBuilding = computed(() => {
  if (!selected.value) return null;
  const building = campus.buildings.find(b => b.id === selected.value), venue = venues.find(v => v.id === selected.value);
  const profile = building ? profileFor(building) : {};
  return { ...building, ...venue, short: venue?.short || building?.name || '校园建筑', indoor: building ? buildingIndoor(building) : null, scenic: profile.scenic };
});
const buildingWalk = computed(() => {
  const building = nearbyBuildings.value.find(item => item.id === selected.value);
  return building ? `直线距离约 ${Math.round(building.distance)} 米` : '建筑位置见地图';
});
const results = computed(() => {
  const value = search.value.trim().toLowerCase();
  if (!value) return [];
  return campus.buildings.filter(building => building.name.toLowerCase().includes(value)
    || matchedActivities.value.some(activity => activity.building === building.id
      && (activity.title || '').toLowerCase().includes(value))).slice(0, 6);
});
const venuePage = ref(0), activityPage = ref(0), likedPage = ref(0);
const showAllLiked = ref(false);
const likedPreview = sessionShuffle('map-demo-liked', campusActivities).slice(0, 3);
const likedActivities = computed(() => showAllLiked.value ? campusActivities : likedPreview);
function showAll(section) {
  if (section === 'liked') showAllLiked.value = true;
}
const buildingPalette = ['pink', 'yellow', 'blue', 'mint'];
const venuePencil = Object.fromEntries(sessionShuffle('map-demo-venues', venues).map((venue, index) => [venue.id, buildingPalette[index % buildingPalette.length]]));
const venueCards = computed(() => nearbyBuildings.value.map((building, index) => ({
  ...building,
  short: building.name,
  distanceLabel: `直线约 ${Math.round(building.distance)} 米`,
  pencil: buildingPalette[index % buildingPalette.length],
})));
function activityIcon(type) { return categories[type]?.icon || 'star'; }
function activityPencil(type) { return categories[type]?.pencil || 'yellow'; }
const pencilInk = { yellow: '#ffdf32', blue: '#9ac8f2', mint: '#7ec9a8', pink: '#f4b2ab', lavender: '#c9b6f0' };
function activityInk(type) { return pencilInk[activityPencil(type)] || pencilInk.yellow; }
function buildingPencil(id) { return venuePencil[id] || 'yellow'; }
function startTime(time) { return time.split('–')[0]; }
function liveTime(value) { return new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(value)); }
function liveTimeRange(item) { return 'activity_date' in item ? timeLabel(item) : item.start_at ? `${liveTime(item.start_at)}${item.end_at ? `–${liveTime(item.end_at)}` : ' 开始（结束时间未知）'}` : '开始时间待定'; }
const locationState = computed(() => locationTrackingState.value === 'located' && outsideCampus.value ? 'outside-campus' : locationTrackingState.value);
const locationHint = computed(() => ({
  locating: '正在获取当前位置…',
  disabled: '应用定位已关闭；请在“我的 → 账户与隐私”开启。',
  'permission-denied': '未获得位置权限；点击定位按钮可再次尝试。',
  unavailable: '系统定位未开启或暂不可用；请检查系统定位开关后重试。',
  timeout: '定位超时；请确认系统定位已开启，在信号较好处点击定位按钮重试。',
  unsupported: '此设备暂不支持定位。',
  'outside-campus': '当前位置不在燕园离线地图范围内。',
}[locationState.value] || ''));
function screenAngle() {
  const angle = window.screen?.orientation?.angle;
  return Number.isFinite(angle) ? angle : 0;
}
function applyDeviceHeading() {
  if (!deviceLocation.value) return;
  // A web deviceorientation event has no synchronous "current value" API.
  // Keep north visible from the moment location is available, then replace it
  // on every live native/web sensor event.
  const heading = latestNativeHeading ?? latestWebSensorHeading ?? orientationHeading(latestOrientation, screenAngle()) ?? 0;
  const previous = deviceLocation.value.heading;
  if (previous === heading) return;
  deviceLocation.value = { ...deviceLocation.value, heading };
}
function scheduleDeviceHeading() {
  // 传感器可在一帧内给出多次读数；合并到下一次绘制，既不丢弃细微转向，也不重复重画地图。
  if (deviceHeadingFrame) return;
  deviceHeadingFrame = requestAnimationFrame(() => {
    deviceHeadingFrame = 0;
    applyDeviceHeading();
  });
}
function updateDeviceHeading(event) {
  latestOrientation = { alpha: event.alpha, webkitCompassHeading: event.webkitCompassHeading };
  scheduleDeviceHeading();
}
function updateNativeDeviceHeading(heading) {
  latestNativeHeading = normalizeHeading(heading);
  scheduleDeviceHeading();
}
function startAbsoluteWebHeadingSensor() {
  // The legacy DeviceOrientationEvent has no getter for a pre-existing value:
  // it only reports when the browser dispatches its next event. The Generic
  // Sensor API actively samples the current physical pose as soon as started.
  const Sensor = Reflect.get(window, 'AbsoluteOrientationSensor');
  if (typeof Sensor !== 'function') return;
  try {
    const sensor = new Sensor({ frequency: 60, referenceFrame: 'screen' });
    sensor.addEventListener('reading', () => {
      latestWebSensorHeading = orientationSensorHeading(sensor.quaternion);
      scheduleDeviceHeading();
    });
    sensor.addEventListener('error', () => { /* legacy deviceorientation remains the fallback */ });
    sensor.start();
    webOrientationSensor = sensor;
  } catch { /* unsupported, blocked, or unavailable sensor falls back below */ }
}
function startWebHeadingListener() {
  latestNativeHeading = latestWebSensorHeading = null;
  window.addEventListener('deviceorientationabsolute', updateDeviceHeading, true);
  window.addEventListener('deviceorientation', updateDeviceHeading, true);
  window.addEventListener('orientationchange', scheduleDeviceHeading, true);
  window.screen?.orientation?.addEventListener('change', scheduleDeviceHeading);
  startAbsoluteWebHeadingSensor();
  // Start immediately rather than waiting for the first physical rotation.
  scheduleDeviceHeading();
}
function stopWebHeadingListener() {
  window.removeEventListener('deviceorientationabsolute', updateDeviceHeading, true);
  window.removeEventListener('deviceorientation', updateDeviceHeading, true);
  window.removeEventListener('orientationchange', scheduleDeviceHeading, true);
  window.screen?.orientation?.removeEventListener('change', scheduleDeviceHeading);
  try { webOrientationSensor?.stop(); } catch { /* sensor may already be stopped */ }
  webOrientationSensor = null;
  latestWebSensorHeading = null;
}
async function startDeviceHeadingListener() {
  const generation = ++headingListenerGeneration;
  const stop = await watchAndroidDeviceHeading(updateNativeDeviceHeading);
  if (generation !== headingListenerGeneration) {
    await stop?.();
    return;
  }
  if (stop) {
    stopNativeHeading = stop;
    return;
  }
  startWebHeadingListener();
}
function stopDeviceHeadingListener() {
  headingListenerGeneration++;
  stopWebHeadingListener();
  const stop = stopNativeHeading;
  stopNativeHeading = null;
  latestNativeHeading = null;
  void stop?.();
}
async function requestDeviceHeadingPermission() {
  const orientationEvent = globalThis.DeviceOrientationEvent;
  const requestPermission = orientationEvent && Reflect.get(orientationEvent, 'requestPermission');
  if (typeof requestPermission !== 'function') return;
  try { await requestPermission.call(orientationEvent); } catch { /* requires an explicit user gesture on some browsers */ }
}
function openLiveActivity(activity, { preserveRequest = false } = {}) {
  if (!preserveRequest) { favoriteRouteGeneration++; routeController?.abort(); requestedActivityId.value = null; }
  favoriteRouteLoading.value = false;
  favoriteRouteError.value = ''; routedActivity.value = null;
  if (!selected.value) drawerBeforeSelection = drawer.value?.getState() ?? 'middle';
  selected.value = activity.building; liveDetail.value = activity; detail.value = null;
  const building = campus.buildings.find(item => item.id === activity.building);
  const position = building && resolveIndoorLocation(building, activity.location_resolution);
  floor.value = position?.floor?.level ?? 0;
  selectedRoom.value = position?.room?.id ?? null;
  drawer.value?.setState('expanded');
}
function syncPage(event, which) {
  const card = event.currentTarget.firstElementChild;
  if (!card) return;
  const index = Math.max(0, Math.round(event.currentTarget.scrollLeft / (card.offsetWidth + 10)));
  if (which === 'venue') venuePage.value = index;
  else if (which === 'liked') likedPage.value = index;
  else activityPage.value = index;
}
function placeLine(activity) {
  const venue = venues.find(item => item.id === activity.building);
  return [venue?.short || activity.place || '校园', `${activity.floor}F`, activity.room].filter(Boolean).join(' · ');
}
function openActivity(activity, { expand = true } = {}) {
  if (!activity?.building) return;
  selectedRoom.value = null;
  if (!selected.value) drawerBeforeSelection = drawer.value?.getState() ?? 'middle';
  selected.value = activity.building;
  // Demonstration room numbers do not establish positions in the real indoor catalog.
  const building = campus.buildings.find(item => item.id === activity.building);
  floor.value = building ? buildingIndoor(building).floors[0]?.level || 1 : 1;
  detail.value = activity;
  search.value = '';
  drawer.value?.setState(expand ? 'expanded' : 'middle');
}
const removeBackHandler = registerBackHandler(() => {
  if (liveDetail.value) { liveDetail.value = null; return true; }
  if (detail.value) { closeDetail(); return true; }
  if (selected.value) { select(null); return true; }
  if (search.value) { search.value = ''; return true; }
  return false;
});
onBeforeUnmount(() => { favoriteRouteGeneration++; routeController?.abort(); removeBackHandler(); cancelAnimationFrame(deviceHeadingFrame); stopDeviceHeadingListener(); });
function closeDetail() {
  detail.value = null;
  drawer.value?.setState(drawer.value?.getState() || 'expanded');
}
function select(id) {
  selectedRoom.value = null;
  favoriteRouteGeneration++;
  routeController?.abort(); requestedActivityId.value = null;
  favoriteRouteLoading.value = false; favoriteRouteError.value = '';
  focusPoint.value = null; routedActivity.value = null; detail.value = null; liveDetail.value = null;
  if (id) {
    // 只记录进入建筑探索前的档位，切换建筑或查看详情不覆盖这份状态。
    if (!selected.value) drawerBeforeSelection = drawer.value?.getState() ?? 'middle';
    drawer.value?.collapse();
  } else {
    if (drawerBeforeSelection !== null) drawer.value?.setState(drawerBeforeSelection);
    drawerBeforeSelection = null;
  }
  selected.value = id; search.value = '';
  const building = campus.buildings.find(item => item.id === id);
  floor.value = building ? buildingIndoor(building).floors[0]?.level || 1 : 1;
}
function syncDeviceLocation(location) {
  if (!location) { deviceLocation.value = null; outsideCampus.value = false; return; }
  const nextLocation = toDeviceMapLocation(location);
  if (!nextLocation || !isWithinCampusLocationRange(nextLocation.point, campus.boundary)) {
    deviceLocation.value = null;
    outsideCampus.value = true;
    return;
  }
  outsideCampus.value = false;
  deviceLocation.value = preserveHeading(nextLocation, deviceLocation.value?.heading);
  applyDeviceHeading();
  if (centerAfterNextLocation || !centeredOnDevice) {
    centerAfterNextLocation = false;
    void centerOnDeviceLocation();
  }
}
async function centerOnDeviceLocation() {
  const point = deviceLocation.value?.point;
  if (!point || !scene.value) return false;
  favoriteRouteGeneration++; favoriteRouteLoading.value = false;
  centeredOnDevice = true;
  // Explicitly locating exits exploration and restores each map's fixed
  // location view: CampusPlan resets scale and CampusScene resets its camera
  // offset, rather than merely moving the existing viewport.
  drawerBeforeSelection = null; selected.value = null; liveDetail.value = null; detail.value = null; focusPoint.value = null; routedActivity.value = null;
  await nextTick();
  scene.value?.locate(point);
  return true;
}
async function locate({ requestHeading = false } = {}) {
  if (locationTrackingState.value === 'disabled') return;
  if (locationState.value === 'locating') return;
  if (requestHeading) await requestDeviceHeadingPermission();
  // The last foreground fix is already suitable for an immediate, predictable
  // re-center. A browser's fresh getCurrentPosition call can legitimately take
  // up to its timeout, so it must not make the control look unresponsive.
  await centerOnDeviceLocation();
  if (locationTrackingState.value !== 'located' || !deviceLocation.value) {
    // A retry may replace an old marker too; re-center once its next usable
    // callback arrives even if we could immediately show the previous fix.
    centerAfterNextLocation = true;
    await restartLocationTracking();
  }
  // A location button must not deliberately re-center on an old watcher value.
  // The shared watch continues in the background; this one-shot request is only
  // for this explicit user action.
  const refreshed = await refreshCurrentLocation();
  if (refreshed.status === 'success') await centerOnDeviceLocation();
}
async function setMode(value) {
  if (value === mode.value) return;
  if (mode.value === '2d') planView.value = scene.value?.getView();
  // 普通模式切换应聚焦当前选中目标，不能沿用上一轮二维视角。
  // 详情返回直接恢复快照，不经过此处，仍保留用户的平移和缩放。
  if (value === '2d' && (selected.value || focusPoint.value)) planView.value = null;
  sceneView.value = null;
  // 两种地图共用建筑、楼层和抽屉状态，切换后继续查看同一处活动。
  mode.value = value; search.value = '';
  await nextTick();
}
async function applyActivityRoute(restoreId = null, { preserveBrowse = false } = {}) {
  const raw = typeof restoreId === 'string' ? restoreId : route.query.activity;
  const id = Array.isArray(raw) ? raw[0] : raw;
  const generation = ++favoriteRouteGeneration;
  routeController?.abort();
  favoriteRouteError.value = '';
  favoriteRouteLoading.value = false;
  requestedActivityId.value = null;
  liveDetail.value = null; routedActivity.value = null;
  if (id && isInformationId(id)) {
    // Explicit public activity routes work without login or a GPS fix.
    centeredOnDevice = true;
    favoriteRouteLoading.value = true;
    requestedActivityId.value = id; focusPoint.value = null;
    const active = new AbortController(); routeController = active;
    const timeout = setTimeout(() => active.abort(), 15000);
    try {
      const item = activityMapSummary(await fetchActivity(id, active.signal));
      if (generation !== favoriteRouteGeneration) return false;
      if (!item.building || !campus.buildings.some(building => building.id === item.building)) { favoriteRouteError.value = '活动没有可显示的地图地点，可在活动详情中查看原文。'; return true; }
      centeredOnDevice = true;
      if (preserveBrowse && selected.value === item.building) liveDetail.value = item;
      else {
        sceneView.value = null; planView.value = null;
        openLiveActivity(item, { preserveRequest: true });
      }
      routedActivity.value = { id: item.id, title: item.title };
    } catch (error) {
      if (generation === favoriteRouteGeneration) favoriteRouteError.value = active.signal.aborted ? '活动读取超时，请重试。' : error instanceof Error ? error.message : '活动加载失败。';
    } finally {
      clearTimeout(timeout);
      if (generation === favoriteRouteGeneration) favoriteRouteLoading.value = false;
    }
    return generation === favoriteRouteGeneration;
  }
  const item = activities.find(activity => activity.id === id);
  if (!item) { if (id) favoriteRouteError.value = '活动链接无效，请从活动列表重新进入。'; return false; }
  mode.value = '3d';
  await nextTick();
  if (item.building) openActivity(item, { expand: false });
  else select(null);
  focusPoint.value = item.mapPosition || null;
  routedActivity.value = item;
}
if (restoredBrowse) {
  mode.value = restoredBrowse.mode; search.value = restoredBrowse.search;
  selected.value = restoredBrowse.selected; floor.value = restoredBrowse.floor; selectedRoom.value = restoredBrowse.room;
  radius.value = restoredBrowse.radius; keyword.value = restoredBrowse.keyword; today.value = restoredBrowse.today;
  planView.value = restoredBrowse.planView; sceneView.value = restoredBrowse.sceneView;
  drawerBeforeSelection = restoredBrowse.drawerBeforeSelection;
  centeredOnDevice = true;
}
onBeforeRouteLeave(to => {
  if (to.path !== '/detail') return;
  mapBrowseContext.save(window.history.state?.position, {
    mode: mode.value, search: search.value, selected: selected.value, floor: floor.value, room: selectedRoom.value,
    radius: radius.value, keyword: keyword.value, today: today.value, liveId: liveDetail.value?.id || null,
    drawer: drawer.value?.getState() || 'middle', drawerScroll: drawer.value?.getScroll() || 0, drawerBeforeSelection,
    planView: mode.value === '2d' ? scene.value?.getView() || planView.value : planView.value,
    sceneView: mode.value === '3d' ? scene.value?.getView() || sceneView.value : sceneView.value,
  });
});
function browseSignature() {
  return JSON.stringify([mode.value, selected.value, floor.value, selectedRoom.value, search.value,
    radius.value, keyword.value, today.value, drawer.value?.getState(), drawer.value?.getScroll()]);
}
onMounted(async () => {
  void startDeviceHeadingListener();
  if (restoredBrowse) {
    if (restoredBrowse.liveId) {
      const before = browseSignature();
      const current = await applyActivityRoute(restoredBrowse.liveId, { preserveBrowse: true });
      if (!current || before !== browseSignature()) return;
    }
    drawer.value?.setState(restoredBrowse.drawer);
    void nextTick(() => drawer.value?.setScroll(restoredBrowse.drawerScroll));
  } else void applyActivityRoute();
});
watch(() => route.query.activity, () => applyActivityRoute());
watch(currentLocation, syncDeviceLocation, { immediate: true });
watch(scene, value => { if (value && !centeredOnDevice) void centerOnDeviceLocation(); });
// A changed query must not leave an old event detail visible.
watch(matchedActivities, records => { if (liveDetail.value && routedActivity.value?.id !== liveDetail.value.id) liveDetail.value = records.find(item => item.id === liveDetail.value.id) || null; });
const mapActivities = computed(() => matchedActivities.value.map(item => {
  const building = campus.buildings.find(candidate => candidate.id === item.building);
  return { ...item, floor: building ? resolveIndoorLocation(building, item.location_resolution).floor?.level ?? null : null };
}));
</script>

<template>
  <section id="page-title" class="map-page" aria-label="燕园活动探索" tabindex="-1">
    <div class="map-rule" aria-hidden="true"></div>
    <div class="map-stage" :class="{ 'building-focus': selected, 'plan-mode': mode === '2d' }" :style="{ '--drawer-occlusion': `${drawerOcclusion}px` }">
        <CampusScene v-if="mode === '3d'" ref="scene" :starting-view="sceneView" :focus-inset="mapFocusInset" :focus-point="focusPoint" :device-location="deviceLocation" :nearby-buildings="nearbyBuildings" :selected="selected" :floor="floor" :room="selectedRoom" :activities="mapActivities" @select="select" @floor="selectFloor" @room="selectRoom" />
        <CampusPlan v-else ref="scene" :focus-inset="mapFocusInset" :focus-point="focusPoint" :device-location="deviceLocation" :selected="selected" :activities="mapActivities" :starting-view="planView" @select="select" />
        <span v-if="mode === '3d'" class="campus-caption">北京大学 · 燕园</span><p v-if="locationHint" class="location-note" role="status">{{ locationHint }}</p>
        <div class="map-hint">{{ routedActivity ? `${routedActivity.title}${focusPoint ? ' · 地点示意' : ` · ${floor}F`}` : mode === '2d' ? selected ? '俯视建筑 · 下方查看活动与室内资料' : '点建筑查看活动 · 拖动平移 · 双指缩放' : currentBuilding?.scenic ? '拖动环绕博雅塔 · 缩小看看未名湖' : selected ? '点楼层查看已登记信息 · 拖动查看另一侧' : '点建筑，查看活动与室内资料' }}</div>
      <OsmAttribution v-if="mapAttributionVisible" class="map-attribution" />
      <div class="map-overlay">
      <div class="map-search-wrap">
        <label v-sketch class="map-search sketch sketch-white"><AppIcon name="pin" /><input v-model="search" type="search" placeholder="找建筑或已查询活动…" aria-label="搜索燕园建筑或已查询活动" autocomplete="off" /><span class="search-campus">燕园</span></label>
        <div v-if="search.trim()" class="search-results" role="region" aria-label="本地搜索结果">
          <button v-for="building in results" :key="building.id" @click="select(building.id)"><AppIcon name="map" /><span>{{ building.name }}</span><span>↗</span></button>
          <p v-if="!results.length">没有找到，试试建筑名称或已查询活动标题。</p>
        </div>
      </div>
      </div>
      <div class="map-rail">
        <div v-sketch class="mode-switch sketch sketch-white sketch-cast" data-cast="blue" role="tablist" aria-label="地图显示模式">
          <button v-for="item in ['3d', '2d']" :key="`${item}-${mode === item}`" v-sketch class="mode-tab" :class="mode === item ? 'sketch pencil-fill sketch-fill-only' : ''" :data-pencil="mode === item ? 'blue' : undefined" type="button" role="tab" :aria-selected="mode === item" @click="setMode(item)">{{ item.toUpperCase() }}</button>
        </div>
        <div class="map-tools" aria-label="地图控制">
          <button v-sketch class="sketch" aria-label="放大地图" @click="scene?.zoom(.8)">＋</button>
          <button v-sketch class="sketch" aria-label="缩小地图" @click="scene?.zoom(1.25)">−</button>
          <button v-sketch class="sketch locate-button" :data-pencil="deviceLocation ? 'blue' : undefined" aria-label="查看当前位置或重试定位" @click="locate">◎</button>
        </div>
      </div>
    </div>
    <ActivityDrawer ref="drawer" @measure="mapFocusInset = $event" @layout="onDrawerLayout">
      <p v-if="favoriteRouteLoading" role="status">正在读取活动…</p>
      <p v-if="favoriteRouteError" role="alert">{{ favoriteRouteError }}<button type="button" @click="applyActivityRoute(requestedActivityId, { preserveBrowse: true })">重试</button><RouterLink v-if="requestedActivityId" :to="activityDetailRoute({ id: requestedActivityId })">查看活动详情</RouterLink></p>
      <details v-if="!selected && !detail" class="query-filters">
        <summary>筛选 · {{ radius }} 米 · {{ today ? '仅今天' : '今天至后天' }}</summary>
        <label>范围 <select v-model.number="radius" aria-label="搜索半径"><option :value="100">100 米</option><option :value="300">300 米</option><option :value="500">500 米</option><option :value="1000">1 千米</option></select></label>
        <input v-model="keyword" aria-label="活动关键词" placeholder="活动关键词" maxlength="500">
        <label><input v-model="today" type="checkbox">仅今天（北京时间）</label>
        <button type="button" @click="refreshActivities">重新定位与刷新</button>
      </details>
      <template v-if="liveDetail">
        <section class="activity-intro" :aria-label="liveDetail.title || '活动详情'">
          <div class="intro-head"><button class="intro-back" type="button" aria-label="返回建筑" @click="liveDetail = null"><AppIcon name="back" /></button><span class="live-label">{{ liveDetail.platform === "demo" ? "合成演示活动" : (liveDetail.source_name || "已查询活动") }}</span></div>
          <h2 class="live-title">{{ liveDetail.title || '未命名活动' }}</h2>
          <FavoriteButton :id="liveDetail.id" :platform="liveDetail.platform" />
          <p class="intro-fact"><AppIcon name="clock" /><strong>{{ liveTimeRange(liveDetail) }}</strong></p>
          <p class="intro-fact"><AppIcon name="pin" /><strong>{{ liveDetail.location }}</strong></p>
          <p v-if="activityLabels[liveDetail.activity_status]" role="status">{{ activityLabels[liveDetail.activity_status] }}</p>
          <p class="intro-fact">{{ liveDetail.location_resolution?.room ? `${currentBuilding ? buildingIndoor(currentBuilding).roomTerm || '教室' : '空间'} ${liveDetail.location_resolution.room}` : "场地详情见原文" }} · {{ liveDetail.location_resolution?.floor || "楼层未确认" }}</p><p class="intro-copy">{{ liveDetail.summary }}</p>
          <RouterLink class="intro-more" :to="activityDetailRoute(liveDetail)">查看活动详情与变更</RouterLink>
          <a v-if="liveDetail.source_url" class="intro-more live-source" :href="liveDetail.source_url" target="_blank" rel="noopener noreferrer">查看原文 <AppIcon name="chevron" /></a>
          <p v-else class="live-source-note">此信息没有公开原文链接；来源平台：{{ liveDetail.platform }}。</p>
        </section>
      </template>
      <template v-else-if="detail">
        <section class="activity-intro" :aria-label="detail.title" :style="{ '--intro-ink': activityInk(detail.category) }">
          <div class="intro-head">
            <button class="intro-back" type="button" aria-label="返回楼层地图" @click="closeDetail"><AppIcon name="back" /></button>
            <span v-sketch class="intro-pill sketch pencil-fill sketch-cast" :data-pencil="activityPencil(detail.category)" :data-cast="activityPencil(detail.category)"><i :style="{ background: categories[detail.category].mark }"></i>{{ detail.label }}</span>
          </div>
          <div class="intro-title-row">
            <h2 v-sketch :key="detail.id" class="intro-name sketch sketch-white sketch-cast" :data-cast="activityPencil(detail.category)">{{ detail.title }}</h2>
            <div class="intro-actions">
              <FavoriteButton :id="detail.id" platform="demo" />
              <RouterLink v-if="isInformationId(detail.id)" class="intro-view" :to="activityDetailRoute(detail)" aria-label="查看活动详情">
                <span v-sketch class="eye-pencil sketch sketch-white sketch-fill-only" aria-hidden="true"></span>
                <AppIcon name="eye" />
              </RouterLink>
            </div>
          </div>
          <p class="intro-fact"><svg class="intro-solid" viewBox="0 0 32 32" aria-hidden="true"><path fill="currentColor" fill-rule="evenodd" d="M16 4a12 12 0 1 0 .01 0ZM15 9h2v7.2l4.2 2.4-1 1.7-5.2-3V9Z" /></svg><strong>{{ detail.time.replace('–', '-') }}</strong></p>
          <p class="intro-fact"><svg class="intro-solid" viewBox="0 0 32 32" aria-hidden="true"><path fill="currentColor" fill-rule="evenodd" d="M16 2a10 10 0 0 0-10 11c0 8 10 17 10 17s10-9 10-17A10 10 0 0 0 16 2Zm0 7.5a3.5 3.5 0 1 1 0 7 3.5 3.5 0 0 1 0-7Z" /></svg><strong>{{ placeLine(detail) }}</strong></p>
          <h3 class="intro-heading">活动简介<AppIcon class="title-spark" name="spark" /></h3>
          <p class="intro-copy">{{ detail.description }}</p>
          <p class="live-source-note">演示活动，仅供界面预览。</p>
        </section>
      </template>
      <template v-else-if="currentBuilding">
        <div class="building-head">
          <span v-sketch class="building-mark sketch pencil-fill sketch-cast" :data-pencil="buildingPencil(currentBuilding.id)" :data-cast="buildingPencil(currentBuilding.id)" aria-hidden="true">
            <svg class="building-art" viewBox="0 0 48 48"><circle cx="9" cy="27" r="5" fill="#7dbe78"/><circle cx="39" cy="28" r="4.2" fill="#8fce86"/><path d="M8.2 31.5v6M38.4 32v5" stroke="#5f8a58" stroke-width="1.6"/><path d="M16 20.5 24 13l8 7.5" fill="#f4d2c4" stroke="#20304b" stroke-width="1.4" stroke-linejoin="round"/><path d="M17 20.5h14V36H17Z" fill="#fffaf3" stroke="#20304b" stroke-width="1.4"/><path d="M22 36V25.5h4V36M28 36V25.5h3.2" fill="none" stroke="#20304b" stroke-width="1.3"/></svg>
          </span>
          <div class="building-copy">
            <h2>{{ currentBuilding.name || currentBuilding.short }}</h2>
            <p>{{ currentBuilding.scenic ? '燕园地标' : buildingWalk }}</p>
          </div>
          <button class="building-back" type="button" aria-label="返回" @click="select(null)"><AppIcon name="back" /></button>
        </div>
        <section class="live-building">
          <h3>关联活动</h3>
          <button v-for="activity in currentLiveActivities" :key="activity.id" type="button" class="live-building-item" @click="openLiveActivity(activity)">
            <strong>{{ activity.title || '未命名活动' }}</strong><span>{{ liveTimeRange(activity) }} · {{ activity.location }}</span>
          </button>
          <p v-if="activityState === 'loading'" class="live-status">正在查询活动…</p>
          <p v-else-if="activityState === 'waiting'" class="live-status">{{ activityMessage }}</p>
          <p v-else-if="activityState === 'error'" class="live-status">{{ activityMessage }}</p>
          <p v-else-if="!currentLiveActivities.length" class="live-status">暂无可确认属于这栋建筑的活动。</p>
        </section>
        <p v-if="currentBuilding.scenic" class="landmark-note">未名湖东南的十三重密檐塔。{{ mode === '2d' ? '俯视图展示塔顶与湖岸位置，切换 3D 可环绕查看塔身。' : '保留完整外观，拖动地图可环绕查看塔身与湖岸。' }}<small>外观为实景特征的简化建模 · 此地标暂无示例楼层活动</small></p>
        <IndoorExplorer v-if="!currentBuilding.scenic" :building="currentBuilding" :floor="floor" :selected-room="selectedRoom" :activities="matchedActivities"
          @floor="selectFloor" @update:selected-room="selectRoom" @activity="openLiveActivity" />
      </template>
      <template v-else>
        <section class="nearby-block">
          <div class="block-head">
            <div class="block-title"><AppIcon class="title-spark" name="spark" /><h2>附近建筑</h2><AppIcon class="title-spark is-right" name="spark" /></div>
          </div>
          <p v-if="activityState === 'waiting'" class="nearby-status" role="status">{{ activityMessage }} <button  type="button" @click="refreshActivities">重试定位</button></p>
          <p v-if="activityState === 'ready' && !venueCards.length" class="nearby-status">当前范围暂无已登记建筑。</p><p v-if="activityState === 'error'" class="nearby-status">{{ activityMessage }}</p>
          <div class="snap-row" aria-label="附近建筑" @scroll.passive="syncPage($event, 'venue')">
            <button v-for="venue in venueCards" :key="venue.id" v-sketch class="place-card sketch sketch-white sketch-cast" :data-cast="venue.pencil" @click="select(venue.id)">
              <span v-sketch class="place-badge sketch pencil-fill sketch-cast" :data-pencil="venue.pencil" :data-cast="venue.pencil"><AppIcon name="pin" /></span>
              <span class="place-copy"><strong>{{ venue.short }}</strong><span>{{ venue.distanceLabel }}</span></span>
              <AppIcon class="card-forward" name="chevron" />
            </button>
          </div>
          <div v-if="venueCards.length" class="pager" aria-hidden="true"><span v-for="(venue, index) in venueCards" :key="venue.id" :class="{ on: venuePage === index }"></span></div>
        </section>
        <section class="nearby-block">
          <div class="block-head">
            <div class="block-title"><AppIcon class="title-spark" name="spark" /><h2>附近活动</h2><AppIcon class="title-spark is-right" name="spark" /></div>
          </div>
          <p v-if="activityState === 'waiting'" class="nearby-status">{{ activityMessage }}</p>
          <p v-else-if="activityState === 'loading'" class="nearby-status" role="status">{{ activityMessage }}</p>
          <p v-else-if="activityState === 'error'" class="nearby-status" role="alert">{{ activityMessage }} <button type="button" @click="refreshActivities">重试查询</button></p>
          <p v-else-if="!nearbyActivities.length" class="nearby-status">暂无可确认的附近活动。</p>
          <div class="snap-row" aria-label="附近活动" @scroll.passive="syncPage($event, 'activity')">
            <button v-for="activity in nearbyActivities" :key="activity.id" v-sketch class="event-card sketch sketch-white sketch-cast" data-cast="blue" @click="openLiveActivity(activity)">
              <span v-sketch class="place-badge sketch pencil-fill sketch-cast" data-pencil="blue" data-cast="blue"><AppIcon name="pin" /></span>
              <span class="event-copy"><small>{{ activity.platform === "demo" ? "合成演示 · " : "" }}{{ activity.location }}</small><strong>{{ activity.title || '未命名活动' }}</strong><span><AppIcon name="clock" />{{ liveTimeRange(activity) }} · 直线约 {{ Math.round(activity.distance) }} 米</span></span>
              <AppIcon class="card-forward" name="chevron" />
            </button>
          </div>
          <div v-if="nearbyActivities.length" class="pager" aria-hidden="true"><span v-for="(activity, index) in nearbyActivities" :key="activity.id" :class="{ on: activityPage === index }"></span></div>
        </section>
        <section class="nearby-block">
          <div class="block-head">
            <div class="block-title"><AppIcon class="title-spark" name="spark" /><h2>猜你喜欢</h2><span class="demo-stamp">演示推荐</span><AppIcon class="title-spark is-right" name="spark" /></div>
            <button class="see-all" type="button" @click="showAll('liked')">查看全部 <AppIcon name="chevron" /></button>
          </div>
          <div class="snap-row" aria-label="猜你喜欢" @scroll.passive="syncPage($event, 'liked')">
            <button v-for="activity in likedActivities" :key="activity.id" v-sketch class="event-card sketch sketch-white sketch-cast" :data-cast="activityPencil(activity.category)" @click="openActivity(activity)">
              <span v-sketch class="place-badge sketch pencil-fill sketch-cast" :data-pencil="activityPencil(activity.category)" :data-cast="activityPencil(activity.category)"><AppIcon :name="activityIcon(activity.category)" /></span>
              <span class="event-copy"><small>{{ activity.label }}</small><strong>{{ activity.title }}</strong><span><AppIcon name="pin" />{{ activity.distance }} · {{ startTime(activity.time) }}</span></span>
              <AppIcon class="card-forward" name="chevron" />
            </button>
          </div>
          <div class="pager" aria-hidden="true"><span v-for="(activity, index) in likedActivities" :key="activity.id" :class="{ on: likedPage === index }"></span></div>
        </section>
        <section class="agent-promo">
          <div v-sketch class="agent-bubble sketch sketch-white sketch-cast" data-cast="blue">
            <h2><span>不知道去哪？</span><svg class="bubble-rays" viewBox="0 0 36 28" aria-hidden="true"><path d="M4 18c7-1 12-2 18-4" /><path d="M8 24c7-3 13-8 18-13" /><path d="M16 26c4-5 7-11 9-17" /></svg></h2>
            <p>让LiLi为你推荐路线与活动！</p>
            <svg class="bubble-tail" viewBox="0 0 32 40" aria-hidden="true"><path d="M2 7c6 3 13 7 20 11-5 2-13 6-19 9" fill="none" stroke="#78b8ed" stroke-width="3.6" stroke-linecap="round" transform="translate(2.4 2.6)" opacity=".78"/><path d="M4 8c5 2 10 5 15 8" fill="none" stroke="#4f95d2" stroke-width="1.8" stroke-linecap="round" transform="translate(3.2 3.4)" opacity=".55"/><path d="M1 4c7 4 14 8 22 13-7 3-15 8-22 12z" fill="#fff"/><path d="M2 6c6 3 13 7 20 11-5 2-13 6-19 9" fill="none" stroke="#20304b" stroke-width="1.7" stroke-linecap="round"/><path d="M3 7.2c5 2.4 11 6 17 9" fill="none" stroke="#20304b" stroke-width=".7" opacity=".5" stroke-linecap="round"/></svg>
          </div>
          <RouterLink v-sketch class="ask-agent sketch pencil-fill sketch-cast" data-pencil="yellow" data-cast="yellow" to="/agent">问问小助手 <AppIcon name="chevron" /></RouterLink>
          <img class="agent-mascot" :src="mascot" alt="" />
        </section>
      </template>
    </ActivityDrawer>
  </section>
</template>

<style scoped>
.location-note { position: absolute; top: 55px; left: 15px; z-index: 5; font-size: 11px; background: #fffdf5; padding: 4px; }
.query-filters { margin: 0 0 14px; font-size: 12px; }
.query-filters label, .query-filters input, .query-filters button { margin: 6px 4px; }
.query-filters input:not([type=checkbox]) { width: 130px; }
.query-filters input, .query-filters select, .query-filters button { font: inherit; }
.map-page { position: relative; display: flex; flex: 1; flex-direction: column; min-width: 0; min-height: 0; outline: none; }
.map-rule { height: 1.5px; flex: 0 0 auto; background: #20304b; }
/* 右下角跟随当前抽屉遮挡高度 --drawer-occlusion，避开搜索框与控件；全展开时隐藏署名。 */
.map-attribution { position: absolute; right: 8px; bottom: calc(var(--drawer-occlusion) + 8px); z-index: 12; }
.map-overlay { position: absolute; top: 8px; left: 0; right: 0; z-index: 8; pointer-events: none; }
.map-search-wrap { position: relative; z-index: 2; margin: 0 17px; pointer-events: auto; }
.map-search { display: flex; align-items: center; gap: 7px; padding: 4px 12px; min-height: 44px; }
.map-search .icon { width: 18px; height: 18px; }
.map-search input { font: inherit; background: transparent; border: 0; color: var(--ink); width: 100%; min-width: 0; font-size: 12px; outline: none; padding: 6px 0; }
.map-search:focus-within { outline: 2px solid #82acd0; outline-offset: 2px; border-radius: 12px; }
.search-campus { font-size: 10px; white-space: nowrap; color: var(--muted); border-left: 1px solid #c8caca; padding-left: 9px; }
.search-results { position: absolute; top: calc(100% + 5px); left: 0; right: 0; padding: 6px 8px; background: #fffdf5; border: 1px solid #87939d; border-radius: 12px; box-shadow: 0 6px 20px #20304b20; }
.search-results button { display: flex; gap: 7px; width: 100%; padding: 12px 4px; align-items: center; background: transparent; border: 0; text-align: left; font-size: 12px; }
.search-results button span:last-child { margin-left: auto; }.search-results .icon { width: 15px; height: 15px; }.search-results p { font-size: 12px; }
.filter-row { display: flex; align-items: center; gap: 6px; padding: 8px 17px 0; pointer-events: auto; }
.filter-chip { flex: none; padding: 7px 10px; min-height: 36px; font-size: 12px; white-space: nowrap; background: transparent; }.demo-stamp { margin-left: auto; font-size: 10px; color: #899287; white-space: nowrap; }
.map-stage { position: relative; min-height: 0; flex: 1; overflow: hidden; background: var(--blue); }
.map-rail { position: absolute; right: 12px; top: 104px; z-index: 6; display: flex; flex-direction: column; align-items: center; gap: 8px; }
.mode-switch { display: grid; grid-template-columns: 1fr; width: 44px; padding: 3px; background: transparent; }
.mode-tab { min-height: 34px; border: 0; background: transparent; font-size: 11px; color: var(--ink); padding: 4px 0; }
.campus-caption { position: absolute; top: 108px; left: 15px; font-size: 11px; color: #6a7c78; pointer-events: none; }
.map-tools { display: grid; gap: 6px; }
.map-tools button { width: 36px; height: 36px; padding: 0; font-size: 21px; background: transparent; }.map-tools .locate-button { font-size: 23px; }
.map-hint { position: absolute; left: 15px; bottom: calc(var(--drawer-occlusion) + 24px); font-size: 10px; color: #526663; background: #f8f8efc4; padding: 4px 7px; border-radius: 6px; pointer-events: none; }
h2 { font-size: 19px; line-height: 1.4; font-weight: 400; margin: 0; }
.building-head { display: flex; align-items: center; gap: 10px; }
.building-mark { display: grid; place-items: center; width: 52px; height: 52px; flex: none; }
.building-art { width: 40px; height: 40px; }
.building-copy { min-width: 0; flex: 1; }
.building-copy h2 { font-size: 18px; line-height: 1.25; -webkit-text-stroke: .25px var(--ink); }
.building-copy p { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: 4px 0 0; font-size: 11px; color: #66788a; }
.open-chip { display: inline-flex; align-items: center; padding: 1px 8px 2px; border-radius: 999px; background: #d7eefc; color: #2a6eae; font-size: 11px; line-height: 1.45; }
.building-back { width: 36px; height: 36px; flex: none; border: 0; background: transparent; padding: 4px; }
.building-back .icon { width: 22px; height: 22px; }
.floor-switch { display: grid; grid-auto-flow: column; grid-auto-columns: 1fr; margin-top: 14px; padding: 3px; background: transparent; }
.floor-tab { position: relative; width: 100%; min-height: 40px; border: 0; background: transparent; font-size: 15px; color: var(--ink); }
.floor-tab + .floor-tab::before { content: ''; position: absolute; left: 0; top: 22%; bottom: 22%; width: 1.5px; background: #20304b; }
.floor-tab[aria-selected='true']::before, .floor-tab[aria-selected='true'] + .floor-tab::before { opacity: 0; }
.floor-head { display: flex; align-items: flex-end; justify-content: space-between; gap: 8px; margin: 16px 2px 8px; }
.floor-count { font-size: 12px; color: #66788a; white-space: nowrap; }
.floor-activity { display: flex; align-items: center; gap: 10px; width: 100%; min-height: 78px; margin-top: 8px; padding: 10px 12px; background: transparent; text-align: left; }
.activity-mark { display: grid; place-items: center; width: 46px; height: 46px; flex: none; }
.activity-mark .icon { width: 24px; height: 24px; }
.activity-body { display: grid; gap: 3px; min-width: 0; }
.activity-kind { justify-self: start; padding: 0 7px; border: 1.4px solid #20304b; border-radius: 999px; background: #fffdf8; font-size: 10px; line-height: 1.6; }
.activity-body strong { font-weight: 400; font-size: 15px; line-height: 1.3; }
.activity-meta { display: flex; flex-wrap: wrap; gap: 8px 12px; }
.activity-meta span { display: inline-flex; align-items: center; gap: 3px; font-size: 11px; color: #66788a; }
.activity-meta .icon { width: 13px; height: 13px; }
.nearby-block { margin-bottom: 4px; }
.nearby-status, .live-status, .demo-note, .live-source-note { margin: 8px 2px 12px; color: #526663; font-size: 12px; line-height: 1.5; }
.nearby-status button { margin-left: 6px; padding: 3px 6px; border: 0; background: transparent; color: #2f78c4; text-decoration: underline; }
.live-building { margin-top: 16px; }.live-building h3 { margin: 0 0 7px; font-size: 17px; font-weight: 400; }
.live-building-item { display: grid; gap: 4px; width: 100%; margin: 5px 0; padding: 10px; border: 1px solid #b5c7d3; border-radius: 10px; background: #f4faff; text-align: left; }
.live-building-item strong { font-size: 14px; font-weight: 400; }.live-building-item span { font-size: 11px; color: #526663; }
.demo-note { margin-top: 14px; }.live-label { font-size: 11px; color: #2f78c4; }.live-title { margin: 12px 0; }
.live-source { display: inline-flex; align-items: center; gap: 5px; text-decoration: none; }
.block-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.block-title { position: relative; display: inline-flex; align-items: center; gap: 4px; }
.block-title h2 { margin: 0; font-size: 22px; line-height: 1.2; background: linear-gradient(#ffe56a, #ffe56a) left 78% / 100% 8px no-repeat; }
.title-spark { width: 12px; height: 12px; color: #f2c431; flex: none; }
.title-spark.is-right { transform: rotate(18deg); }
.see-all { display: inline-flex; align-items: center; gap: 2px; border: 0; background: transparent; color: #2f78c4; font-size: 13px; padding: 0; white-space: nowrap; }
.see-all .icon { width: 14px; height: 14px; transform: rotate(-90deg); }
.snap-row { display: flex; gap: 10px; overflow-x: auto; scroll-snap-type: x mandatory; scrollbar-width: none; padding: 4px 8px 12px 2px; }
.snap-row::-webkit-scrollbar { display: none; }
.place-card, .event-card { display: flex; align-items: center; gap: 8px; flex: 0 0 78%; scroll-snap-align: start; min-height: 74px; padding: 10px; text-align: left; background: transparent; }
.place-badge { display: grid; place-items: center; width: 42px; height: 42px; flex: none; }
.place-badge .icon { width: 22px; height: 22px; }
.place-copy, .event-copy { display: grid; gap: 3px; min-width: 0; }
.place-copy strong, .event-copy strong { font-weight: 400; font-size: 15px; line-height: 1.25; }
.place-copy span, .event-copy > span { display: flex; align-items: center; gap: 3px; font-size: 11px; color: #66788a; }
.place-copy .icon, .event-copy .icon { width: 12px; height: 12px; flex: none; }
.event-copy small { font-size: 10px; color: #7d8b9c; }
.card-forward { width: 16px; height: 16px; margin-left: auto; flex: none; transform: rotate(-90deg); }
.pager { display: flex; justify-content: center; gap: 6px; margin: 0 0 12px; }
.pager span { width: 6px; height: 6px; border-radius: 50%; background: #d5dbe3; }
.pager span.on { background: #20304b; }
.agent-promo { display: grid; grid-template-columns: minmax(0, 1fr) 112px; align-items: center; column-gap: 8px; row-gap: 10px; margin-top: 18px; }
.agent-bubble { position: relative; z-index: 0; grid-column: 1; grid-row: 1; margin-right: 6px; padding: 11px 14px 10px 30px; background: transparent; }
.agent-bubble h2 { display: flex; align-items: center; gap: 2px; margin: 0; font-size: 20px; line-height: 1.2; -webkit-text-stroke: .3px var(--ink); }
.agent-bubble h2 span { white-space: nowrap; background: linear-gradient(#ffe56a, #ffe56a) left 70% / 100% 10px no-repeat; box-decoration-break: clone; -webkit-box-decoration-break: clone; }
.agent-bubble p { margin: 5px 0 0; font-size: 13px; line-height: 1.4; color: #5d6d80; }
.bubble-rays { width: 28px; height: 22px; flex: none; margin-top: 1px; fill: none; stroke: #ffd600; stroke-width: 3.2; stroke-linecap: round; }
.bubble-tail { position: absolute; right: -18px; bottom: 6px; width: 30px; height: 38px; overflow: visible; pointer-events: none; }
.agent-mascot { grid-column: 2; grid-row: 1 / span 2; width: 112px; height: 112px; justify-self: center; align-self: center; object-fit: contain; }
.ask-agent { grid-column: 1; grid-row: 2; justify-self: start; align-self: start; display: inline-flex; align-items: center; gap: 6px; min-height: 44px; margin: 0 0 0 16px; padding: 8px 18px; background: transparent; font-size: 16px; }
.ask-agent .icon { width: 16px; height: 16px; transform: rotate(-90deg); }
.landmark-note { font-size: 12px; line-height: 1.8; color: #657e6e; margin: 12px 0; }.landmark-note small { display: block; margin-top: 7px; font-size: 9px; color: #8c968f; }
.floor-empty { text-align: center; padding: 16px 0; font-size: 12px; color: #8c9c95; line-height: 1.8; }
.activity-intro { display: grid; gap: 12px; padding-bottom: 8px; }
.intro-head { display: flex; align-items: center; gap: 2px; min-height: 36px; }
.intro-pill { justify-self: start; display: inline-flex; align-items: center; gap: 6px; min-height: 28px; padding: 2px 10px; background: transparent; font-size: 13px; }
.intro-pill i { width: 8px; height: 8px; border-radius: 50%; }
.intro-title-row { display: flex; align-items: flex-start; gap: 8px; margin-top: -8px; }
.intro-actions { display: flex; align-items: center; gap: 2px; flex: none; margin-left: auto; }
.intro-back { display: grid; place-items: center; width: 36px; height: 36px; flex: none; border: 0; background: transparent; padding: 6px; color: var(--ink); }
.intro-back .icon { width: 22px; height: 22px; }
.intro-view { position: relative; display: grid; place-items: center; width: 42px; height: 42px; flex: none; border: 0; background: transparent; padding: 6px; color: var(--ink); text-decoration: none; }
.intro-view .icon { position: relative; z-index: 1; width: 28px; height: 28px; }
.eye-pencil { position: absolute; left: 50%; top: 50%; width: 224px; height: 224px; margin: -112px 0 0 -112px; border: 0; transform: scale(.125); pointer-events: none; clip-path: ellipse(39% 31% at 50% 50%); }
.intro-save { position: relative; display: grid; place-items: center; width: 42px; height: 42px; border: 0; background: transparent; padding: 6px; }
.bookmark-pencil { position: absolute; left: 50%; top: 50%; width: 176px; height: 240px; margin: -120px 0 0 -88px; border: 0; transform: scale(.125); pointer-events: none; clip-path: polygon(16.7% 7.8%, 83.3% 7.8%, 83.3% 89.1%, 50% 70.3%, 16.7% 89.1%); }
.intro-save svg { position: relative; z-index: 1; width: 22px; height: 30px; fill: transparent; stroke: var(--ink); stroke-width: 1.8; stroke-linejoin: round; }
.intro-name { width: max-content; max-width: calc(100% - 92px); margin: 0; padding: 10px 14px; font-size: 28px; font-weight: 400; line-height: 1.2; background: transparent; }
.intro-fact { display: flex; align-items: center; gap: 10px; margin: 0; }
.intro-solid { width: 22px; height: 22px; flex: none; color: var(--ink); }
.intro-fact strong { font-weight: 400; font-size: 16px; }
.intro-heading { display: inline-flex; align-items: center; gap: 4px; margin: 4px 0 0; font-size: 20px; font-weight: 400; background: linear-gradient(var(--intro-ink), var(--intro-ink)) left 78% / 4.2em 8px no-repeat; }
.intro-heading .title-spark { color: var(--intro-ink); }
.intro-copy { margin: 0; font-size: 14px; line-height: 1.55; }
.intro-more { justify-self: start; display: inline-flex; align-items: center; gap: 6px; min-height: 44px; margin-top: 4px; padding: 8px 18px; background: transparent; font-size: 16px; }
.intro-more .icon { width: 16px; height: 16px; transform: rotate(-90deg); }
@media (max-width: 359px) { .filter-row { gap: 3px; }.filter-chip { padding: 7px 8px; }.map-search-wrap { margin: 0 15px; }.building-copy h2, .activity-body strong { font-size: 14px; }.activity-meta span { font-size: 10px; }.agent-promo { grid-template-columns: minmax(0, 1fr) 88px; }.agent-bubble h2 { font-size: 18px; }.agent-bubble p { font-size: 12px; }.agent-mascot { width: 88px; height: 88px; } }
</style>
