<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';
import campus from '../../assets/maps/campus.json';
import { center, constrainToBoundary } from './geometry.mjs';
import { accuracyRadius, buildingsAtDeviceLocation } from './device-location.mjs';
import { buildingIndoor, floorGeometryCount, sceneRooms, indoorDisplayGroup, indoorFootprint } from './indoor';
import { initialView } from './view.mjs';
import { mapPalette } from './map-palette.mjs';
import { createBuilding, profileFor, footprintShape, extrudeFootprint } from './architecture.mjs';
import { createVegetation, createWater } from './landscape.mjs';
import { pencilMaterial, pencilEdge } from './pencil-material.mjs';
import { storeysInput, applyStoreysData, transitionModel, animateModel } from './storeys.mjs';
import { createStoreysWorker } from './storeys-worker';

const props = defineProps({ loadPresentation: Function, selected: String, floor: Number, room: String, activities: Array, startingView: Object, nearbyBuildings: { type: Array, default: () => [] }, focusPoint: Array, deviceLocation: Object, focusInset: { type: Number, default: 0 } });
const emit = defineEmits(['select', 'floor', 'room', 'ready']);
const host = ref(null), failed = ref(false), loading = ref(true), labels = ref([]);
const presentationFailed = ref(false);
const modelIdentity = ref(''), modelProgress = ref('0');
const panTarget = ref(initialView.target.filter((_, i) => i !== 1).join(','));
let renderer, scene, camera, controls, observer, frame, buildings = [], focusedModel, floorMeshes = [], tween, pointerStart, disposed = false, locationMarker, locationRing, headingCone, contextBuildings, vegetation, centeredOnDevice = false, translucentLocationBuildings = [];
let storeysWorker, needsRender = true;
let focusedModels = [];
let locationBuildingMaterials = [];
function invalidate() {
  needsRender = true;
  if (!disposed && !loading.value && !frame) frame = requestAnimationFrame(tick);
}
const meshes = new Map(), selectable = [], raycaster = new THREE.Raycaster();
const surfaces = [], waters = [];
let presentation, sceneLayers, presentationVersion = 0;
async function updatePresentation() {
  const version = ++presentationVersion;
  presentation?.dispose();
  presentation = null;
  presentationFailed.value = false;
  highlight();
  if (!sceneLayers || !props.loadPresentation) return;
  try {
    const { createPresentation } = await props.loadPresentation();
    if (disposed || version !== presentationVersion) return;
    presentation = createPresentation(sceneLayers);
    highlight();
  } catch (error) {
    if (disposed || version !== presentationVersion) return;
    presentationFailed.value = true;
    console.warn('地图外观加载失败', error);
  }
}
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
// 水平圆锥位于蓝点朝向一侧，底部向尖端拱起以指示航向。
const locationBlue = 0x4387bb, locationMarkerRadius = 4.5, headingConeRadius = 2.5, headingConeLength = 1.8, headingConeSurfaceGap = 1.3;
const locationRoofOpacity = .16, locationFacadeOpacity = .04;
const initialTarget = new THREE.Vector3(...initialView.target);
const initialCamera = initialTarget.clone().add(new THREE.Vector3(...initialView.offset));
function shape(points) { return footprintShape(points); }
function surface(points, color, y, kind) {
  const g = new THREE.ShapeGeometry(shape(points)); g.rotateX(-Math.PI / 2);
  const m = new THREE.Mesh(g, pencilMaterial({ color, side: THREE.DoubleSide, scale: .3 })); m.position.y = y; m.receiveShadow = true; scene.add(m);
  surfaces.push({ mesh: m, kind });
}
function fly(position, target) {
  tween = { start: performance.now(), from: camera.position.clone(), to: position, targetFrom: controls.target.clone(), targetTo: target, duration: reducedMotion ? 0 : 1050 };
  invalidate();
}
function disposeGroup(group) {
  group.traverse(o => { o.geometry?.dispose(); if (o.material) (Array.isArray(o.material) ? o.material : [o.material]).forEach(m => { m.map?.dispose(); m.dispose(); }); });
  group.removeFromParent();
}
function cacheInterior(model, building) {
  const profile = model.userData.profile, levels = model.userData.storeys;
  if (!model?.userData.storeys || model.userData.floorItems) return;
  const [cx, cz] = center(building.points), xs = building.points.map(p => p[0]), zs = building.points.map(p => p[1]);
  const minX = Math.min(...xs), maxX = Math.max(...xs), minZ = Math.min(...zs), maxZ = Math.max(...zs);
  const width = maxX - minX, length = maxZ - minZ, gap = Math.max(16, Math.max(width, length, 45) * .42);
  const items = [];
  for (const level of levels) {
    const f = level.userData.floor, interior = new THREE.Group(); interior.visible = false; level.add(interior);
    level.userData.interior = interior; level.userData.lift = (f - 1) * gap;
    const slab = new THREE.Mesh(extrudeFootprint(building, .35), pencilMaterial({ color: '#f4ecd8', transparent: true }));
    slab.position.y = .05; slab.receiveShadow = true; slab.userData = { building: building.id, floor: f };
    pencilEdge(slab, { opacity: .48 }); interior.add(slab);
    const rooms = sceneRooms(building, f).map(room => {
      const mesh = new THREE.Mesh(extrudeFootprint({ points: room.polygon }, .55), pencilMaterial({ color: '#e7d9ae' }));
      mesh.position.y = .48;
      mesh.userData = { building: building.id, floor: f, room: room.id, label: room.label, name: room.name, term: buildingIndoor(building).roomTerm || '教室', labelPoint: room.labelPoint };
      pencilEdge(mesh, { opacity: .65 }); interior.add(mesh);
      return mesh;
    });
    presentation?.decorateInterior(interior);
    const label = buildingIndoor(building).floors.find(entry => entry.level === f)?.label || `${f}F`;
    items.push({ buildingId: building.id, level, slab, rooms, floor: f, label, x: maxX + 8, z: cz, events: [] });
  }
  const roof = model.userData.parts.find(p => p.userData.role === 'roof');
  if (roof) roof.userData.lift = levels.length * gap;
  model.userData.floorItems = items;
  model.userData.focusHeight = profile.height + levels.length * gap + (profile.roofRise || 6);
  model.userData.focusRadius = Math.hypot(width, model.userData.focusHeight, length) / 2;
}
function expand() {
  if (!scene || loading.value || failed.value) return;
  const now = performance.now();
  // 从当前坐标反向收拢；不移除原模型，也不新建屋顶或楼体。
  for (const model of focusedModels) if (model.userData.storeys) transitionModel(model, 0, now, reducedMotion ? 0 : 1050);
  const building = buildings.find(b => b.id === props.selected);
  focusedModel = building ? meshes.get(building.id) : null;
  const group = building ? buildings.filter(item => indoorDisplayGroup(building).includes(item.id)) : [];
  focusedModels = group.map(item => meshes.get(item.id)).filter(Boolean);
  floorMeshes = []; modelIdentity.value = focusedModel?.uuid || '';
  const scenic = focusedModel?.userData.profile.scenic;
  for (const model of meshes.values()) model.visible = !building || scenic || focusedModels.includes(model) || !!model.userData.transition;
  contextBuildings.visible = vegetation.visible = !building || !!scenic;
  const locationVisible = !building && Boolean(props.deviceLocation);
  locationMarker.visible = locationRing.visible = locationVisible;
  headingCone.visible = locationVisible && Number.isFinite(props.deviceLocation?.heading);
  renderer.shadowMap.needsUpdate = true; invalidate();
  // 收起只合拢模型；终止尚未完成的聚焦，保留当前相机与观察目标。
  // 返回示例位置由显式 locate() 操作负责。
  if (!building) { tween = null; return; }
  const [cx, cz] = center(building.points);
  if (scenic) {
    const target = new THREE.Vector3(cx, 16, cz);
    fly(target.clone().add(new THREE.Vector3(68, 58, 100)), target); return;
  }
  for (const member of group) cacheInterior(meshes.get(member.id), member);
  floorMeshes = focusedModels.flatMap(model => model.userData.floorItems || []);
  const groupPoints = group.flatMap(member => member.points);
  const xs = groupPoints.map(point => point[0]), zs = groupPoints.map(point => point[1]);
  const width = Math.max(...xs) - Math.min(...xs), length = Math.max(...zs) - Math.min(...zs);
  const fitAngle = Math.min(camera.fov * Math.PI / 360, Math.atan(Math.tan(camera.fov * Math.PI / 360) * camera.aspect));
  if (!floorMeshes.length) {
    const height = focusedModel.userData.profile.height;
    const target = new THREE.Vector3(cx, height / 2, cz);
    const radius = Math.hypot(width, height, length) / 2;
    fly(target.clone().add(new THREE.Vector3(.7, .55, 1.2).normalize().multiplyScalar(radius / Math.sin(fitAngle))), target);
    return;
  }
  const gap = Math.max(16, Math.max(width, length, 45) * .42);
  // The connected wings share a display separation, not measured storey heights.
  for (const model of focusedModels) {
    const levels = model.userData.storeys;
    if (!levels?.length) continue;
    for (const level of levels) level.userData.lift = (level.userData.floor - 1) * gap;
    const roof = model.userData.parts.find(part => part.userData.role === 'roof');
    if (roof) roof.userData.lift = levels.length * gap;
    transitionModel(model, 1, now, reducedMotion ? 0 : 1050);
  }
  updateActivities(); highlight();
  const height = Math.max(...focusedModels.map(model => model.userData.profile.height + (model.userData.storeys?.length || 0) * gap + (model.userData.profile.roofRise || 6)));
  const target = new THREE.Vector3((Math.min(...xs) + Math.max(...xs)) / 2, height * .48, (Math.min(...zs) + Math.max(...zs)) / 2);
  const distance = Math.hypot(width, height, length) / 2 / Math.sin(fitAngle);
  const position = presentation?.floorView?.(groupPoints, height, target, camera)
    || target.clone().add(new THREE.Vector3(.7, .55, 1.2).normalize().multiplyScalar(distance));
  fly(position, target);
}
function highlight() {
  invalidate();
  const selectedRoom = floorMeshes.find(item => item.buildingId === props.selected && item.floor === props.floor)?.rooms.find(mesh => mesh.userData.room === props.room);
  for (const item of floorMeshes) {
    if (presentation?.highlightFloor) {
      presentation.highlightFloor(item, item.buildingId === props.selected && item.floor === props.floor, selectedRoom);
      continue;
    }
    const selectedFloor = item.buildingId === props.selected && item.floor === props.floor && !selectedRoom;
    item.slab.material.color.set(selectedFloor ? '#a9cfe5' : '#f4ecd8');
    item.slab.children[0].material.color.set(selectedFloor ? '#425d70' : '#383d39');
    for (const mesh of item.rooms) {
      mesh.visible = item.floor === props.floor;
      mesh.material.color.set(mesh === selectedRoom ? '#7ec9a8' : '#e7d9ae');
      mesh.position.y = mesh === selectedRoom ? .72 : .48;
    }
  }
}
function updateActivities() {
  invalidate();
  for (const item of floorMeshes) {
    item.events = props.activities.filter(a => a.building === item.buildingId && a.floor === item.floor);

  }
}
function hit(event) {
  if (!pointerStart || Math.hypot(event.clientX - pointerStart.x, event.clientY - pointerStart.y) > 7 || performance.now() - pointerStart.time > 650) return;
  const rect = renderer.domElement.getBoundingClientRect();
  raycaster.setFromCamera(new THREE.Vector2((event.clientX - rect.left) / rect.width * 2 - 1, -(event.clientY - rect.top) / rect.height * 2 + 1), camera);
  const objects = selectable.filter(m => m.visible);
  const visible = object => { for (let o = object; o; o = o.parent) if (!o.visible) return false; return true; };
  const intersection = raycaster.intersectObjects(objects, true).find(item => item.object.isMesh && item.object.userData.building && visible(item.object));
  if (!intersection) return;
  const data = intersection.object.userData;
  if (data.building === props.selected && data.room) emit('room', data.room === props.room ? null : data.room);
  else if (data.building === props.selected && data.floor) emit('floor', data.floor);
  else emit('select', data.building === props.selected ? null : data.building);
}
function coordinate(point) {
  const p = point.clone().project(camera), rect = host.value.getBoundingClientRect();
  return { x: (p.x + 1) * rect.width / 2, y: (1 - p.y) * rect.height / 2, visible: p.z > -1 && p.z < 1 && Math.abs(p.x) < .97 && Math.abs(p.y) < .95 };
}
function chooseLabel(label) {
  if (label.room) emit('room', label.room === props.room ? null : label.room);
  else if (props.selected) emit('floor', label.floor);
  else emit('select', label.id);
}
function tick(now) {
  if (disposed) return;
  frame = null;
  if (disposed || loading.value) return;
  if (tween) {
    const t = tween.duration ? Math.min(1, (now - tween.start) / tween.duration) : 1, ease = t * t * (3 - 2 * t);
    camera.position.lerpVectors(tween.from, tween.to, ease); controls.target.lerpVectors(tween.targetFrom, tween.targetTo, ease);
    if (t === 1) tween = null;
  }
  const moved = controls.update();
  // 在 OrbitControls 应用拖动及惯性后约束目标；相机同步平移，避免到校界时视角歪斜。
  const [x, z] = constrainToBoundary([controls.target.x, controls.target.z], campus.boundary);
  camera.position.x += x - controls.target.x; camera.position.z += z - controls.target.z;
  controls.target.x = x; controls.target.z = z;
  panTarget.value = `${x.toFixed(2)},${z.toFixed(2)}`;
  for (const model of meshes.values()) {
    if (animateModel(model, now)) renderer.shadowMap.needsUpdate = true;
    if (props.selected && !focusedModel?.userData.profile.scenic && !focusedModels.includes(model) && !model.userData.transition) model.visible = false;
  }
  modelProgress.value = (focusedModel?.userData.progress || 0).toFixed(3);
  const animating = Boolean(tween) || [...meshes.values()].some(model => model.userData.transition);
  if (!needsRender && !moved && !animating) return;
  needsRender = false;
  renderer.render(scene, camera);
  // DOM 标签跟随 3D 相机投影，键盘也能点击；不依赖纹理字体或外网资源。
  labels.value = props.selected ? floorMeshes.filter(item => item.buildingId === props.selected).map(f => ({ id: String(f.floor), floor: f.floor, title: `${presentation ? f.label : f.floor + 'F'}${f.events.length ? ` · ${f.events.length} 条活动` : ''}`, count: f.events.length, ...coordinate(new THREE.Vector3(f.x, f.level.position.y + 2, f.z)) })) : [...new Set([...props.activities.map(a => a.building), ...props.nearbyBuildings.map(b => b.id)])].map(id => ({ id, label: buildings.find(b => b.id === id)?.name })).filter(v => v.label).map(v => {
    const b = buildings.find(b => b.id === v.id), c = center(b.points);
    return { id: v.id, title: v.label, count: props.activities.filter(a => a.building === v.id).length, ...coordinate(new THREE.Vector3(c[0], profileFor(b).height + 7, c[1])) };
  });
  for (const item of floorMeshes.filter(item => item.floor === props.floor)) {
    for (const mesh of item.rooms) {
      const data = mesh.userData;
      if (data.room !== props.room) continue;
      labels.value.push({ id: data.room, room: data.room, term: data.term, floor: item.floor, title: `${data.label} · 参考`, description: `${data.label}${data.name && data.name !== data.label ? ` ${data.name}` : ''} · 参考`, count: 0,
        ...coordinate(new THREE.Vector3(data.labelPoint[0], item.level.position.y + 1.5, data.labelPoint[1])) });
    }
  }
  if (moved || animating) invalidate();
}
function zoom(scale) { if (!camera) return; tween = null; camera.position.sub(controls.target).multiplyScalar(scale).add(controls.target); invalidate(); }
function headingGeometry() {
  // 底面中心向尖端拱起，形成与蓝点球面曲率呼应的球冠（纵剖面为 ∩）。
  const capRise = locationMarkerRadius - Math.sqrt(locationMarkerRadius ** 2 - headingConeRadius ** 2);
  const base = Array.from({ length: 13 }, (_, index) => {
    const radius = headingConeRadius * index / 12;
    const height = capRise - (locationMarkerRadius - Math.sqrt(locationMarkerRadius ** 2 - radius ** 2));
    return new THREE.Vector2(radius, height);
  });
  base.push(new THREE.Vector2(0, capRise + headingConeLength));
  const geometry = new THREE.LatheGeometry(base, 32);
  geometry.rotateX(-Math.PI / 2);
  return geometry;
}
function restoreLocationBuilding() {
  for (const { material, opacity, transparent, depthWrite } of locationBuildingMaterials) {
    material.opacity = opacity;
    material.transparent = transparent;
    material.depthWrite = depthWrite;
    material.needsUpdate = true;
  }
  locationBuildingMaterials = [];
  translucentLocationBuildings = [];
}
function isRoofPart(object, model) {
  for (let current = object; current && current !== model; current = current.parent)
    if (current.userData.role === 'roof') return true;
  return false;
}
function revealLocationOverlap(locationBuildings) {
  const models = locationBuildings.map(building => meshes.get(building.id)).filter(Boolean);
  if (models.length === translucentLocationBuildings.length && models.every((model, index) => model === translucentLocationBuildings[index])) return;
  restoreLocationBuilding();
  for (const model of models) {
    model.traverse(object => {
      const materials = object.material ? (Array.isArray(object.material) ? object.material : [object.material]) : [];
      for (const material of materials) {
        locationBuildingMaterials.push({ material, opacity: material.opacity, transparent: material.transparent, depthWrite: material.depthWrite });
        // 楼顶仍保留弱轮廓；外墙、窗格和外立面描边几乎隐去，让定位标清晰可见。
        material.opacity = Math.min(material.opacity, isRoofPart(object, model) ? locationRoofOpacity : locationFacadeOpacity);
        material.transparent = true;
        material.depthWrite = false;
        material.needsUpdate = true;
      }
    });
  }
  translucentLocationBuildings = models;
}
function updateDeviceLocation() {
  if (!locationMarker || !locationRing || !headingCone) return;
  const location = props.deviceLocation;
  revealLocationOverlap(location ? buildingsAtDeviceLocation(location.point, location.accuracy, buildings) : []);
  const visible = Boolean(location);
  locationMarker.visible = locationRing.visible = visible;
  headingCone.visible = visible && Number.isFinite(location?.heading);
  if (!location) return;
  locationMarker.position.set(location.point[0], locationMarkerRadius, location.point[1]);
  locationRing.position.set(location.point[0], .25, location.point[1]);
  // Keep the unit-circle GPU geometry alive while foreground tracking emits
  // frequent updates.  Recreating and disposing a geometry for every sample
  // causes unnecessary WebGL resource churn on Android emulators.
  const ringRadius = accuracyRadius(location.accuracy);
  locationRing.scale.set(ringRadius, ringRadius, 1);
  if (Number.isFinite(location.heading)) {
    const headingRadians = location.heading * Math.PI / 180;
    const surfaceOffset = locationMarkerRadius + headingConeSurfaceGap;
    headingCone.position.set(
      location.point[0] + Math.sin(headingRadians) * surfaceOffset,
      locationMarkerRadius,
      location.point[1] - Math.cos(headingRadians) * surfaceOffset,
    );
    headingCone.rotation.y = -headingRadians;
  }
  renderer.shadowMap.needsUpdate = true;
  invalidate();
}
function locate(point = props.deviceLocation?.point) {
  if (!scene || !point) return;
  const target = new THREE.Vector3(point[0], initialTarget.y, point[1]);
  fly(target.clone().add(new THREE.Vector3(...(presentation?.offset || initialView.offset))), target);
}
function focusPlace() {
  if (!scene || loading.value || !props.focusPoint) return;
  const target = new THREE.Vector3(props.focusPoint[0], initialTarget.y, props.focusPoint[1]);
  fly(target.clone().add(new THREE.Vector3(...(presentation?.offset || initialView.offset))), target);
}
defineExpose({ zoom, locate, getView: () => camera && controls ? { position: camera.position.toArray(), target: controls.target.toArray() } : null });
function resizeViewport() {
  if (!renderer || !camera || !host.value) return;
  const { width, height } = host.value.getBoundingClientRect();
  renderer.setSize(width, height);
  // 聚焦中心仍在默认抽屉上方，但完整画布延伸到 Tab，隐藏抽屉后不露空白。
  // 抽屉换档不改变该视口或相机，避免动画中地图跳动。
  camera.setViewOffset(width, Math.max(1, height - props.focusInset), 0, 0, width, height);
  invalidate();
}
watch(() => props.selected, expand);
watch(() => props.focusPoint, focusPlace);
watch(() => props.deviceLocation, (location, previous) => {
  updateDeviceLocation();
  const pointChanged = !previous || location?.point?.some((value, index) => value !== previous.point?.[index]);
  if (!loading.value && location && pointChanged && !centeredOnDevice) { centeredOnDevice = true; locate(); }
});
watch(() => props.focusInset, resizeViewport);
watch(() => props.loadPresentation, updatePresentation);
watch(() => props.floor, highlight);
watch(() => props.room, highlight);
watch(() => props.activities, updateActivities);
watch(() => props.nearbyBuildings, updateActivities);
onMounted(async () => {
  try {
    let sliceStarted = performance.now();
    async function yieldToPage() {
      if (performance.now() - sliceStarted < 5) return;
      await new Promise(resolve => setTimeout(resolve, 0));
      sliceStarted = performance.now();
    }
    scene = new THREE.Scene(); scene.background = new THREE.Color(mapPalette.sky); scene.fog = new THREE.Fog(mapPalette.sky, 650, 2000);
    camera = new THREE.PerspectiveCamera(42, 1, 1, 7000); camera.position.copy(initialCamera);
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false }); renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setClearColor(mapPalette.sky); renderer.outputColorSpace = THREE.SRGBColorSpace; renderer.toneMapping = THREE.NoToneMapping;
    renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFShadowMap; renderer.shadowMap.autoUpdate = false;
    renderer.domElement.setAttribute('aria-label', '燕园三维地图，拖动旋转，双指缩放。建筑也可通过下方列表选择。');
    host.value.prepend(renderer.domElement);
    controls = new OrbitControls(camera, renderer.domElement); controls.target.copy(initialTarget); controls.enableDamping = true;
    controls.minDistance = 65; controls.maxDistance = 2350; controls.minPolarAngle = .25; controls.maxPolarAngle = Math.PI * .46; controls.enablePan = true;
    controls.screenSpacePanning = false;
    controls.addEventListener('start', () => { tween = null; });
    controls.addEventListener('change', invalidate);
    scene.add(new THREE.HemisphereLight(0xfffdf4, 0xeee8c7, 1.05));
    const sun = new THREE.DirectionalLight(0xffffff, .65); sun.position.set(-450, 800, 450); sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048); Object.assign(sun.shadow.camera, { left: -1250, right: 1250, top: 1250, bottom: -1250, near: 10, far: 2400 }); sun.shadow.bias = -.0002; sun.shadow.normalBias = .5; scene.add(sun);
    // 校界只用于交互范围；连续地面跨过校界，远处以同色雾自然淡出。
    surface([[-4000, -4000], [4000, -4000], [4000, 4000], [-4000, 4000]], mapPalette.ground, 0, 'ground');
    for (const g of [...campus.green, ...campus.context.green]) {
      surface(g.points, g.kind === 'pitch' ? mapPalette.pitch : mapPalette.green, .07, g.kind === 'pitch' ? 'pitch' : 'meadow');
      await yieldToPage(); if (disposed) return;
    }
    for (const w of [...campus.water, ...campus.context.water]) {
      const water = createWater(w); scene.add(water); waters.push({ group: water, footprint: w });
      await yieldToPage(); if (disposed) return;
    }
    const roadVertices = [];
    for (const road of campus.context.roads) {
      const [a, b] = road.points, dx = b[0] - a[0], dz = b[1] - a[1], length = Math.hypot(dx, dz);
      if (!length) continue;
      const nx = -dz / length * road.width / 2, nz = dx / length * road.width / 2;
      const p = [[a[0] + nx, .23, a[1] + nz], [b[0] + nx, .23, b[1] + nz], [b[0] - nx, .23, b[1] - nz], [a[0] - nx, .23, a[1] - nz]];
      [0, 1, 2, 0, 2, 3].forEach(i => roadVertices.push(...p[i]));
      await yieldToPage(); if (disposed) return;
    }
    const roads = new THREE.BufferGeometry(); roads.setAttribute('position', new THREE.Float32BufferAttribute(roadVertices, 3)); roads.computeVertexNormals();
    const roadMesh = new THREE.Mesh(roads, pencilMaterial({ color: mapPalette.road, side: THREE.DoubleSide, scale: .5 })); roadMesh.receiveShadow = true; scene.add(roadMesh);
    buildings = campus.buildings.map(indoorFootprint);
    storeysWorker = createStoreysWorker();
    for (const b of buildings) {
      const mesh = createBuilding(b); scene.add(mesh);
      const count = floorGeometryCount(buildingIndoor(b));
      if (!mesh.userData.profile.scenic && count) {
        const data = await storeysWorker.prepare(storeysInput(mesh, b, count));
        if (disposed) return;
        applyStoreysData(mesh, b, data);
      }
      meshes.set(b.id, mesh); selectable.push(mesh);
      await yieldToPage(); if (disposed) return;
    }
    storeysWorker.dispose(); storeysWorker = null;
    // 周边是实际轮廓的背景模型，合并绘制，避免增加数百次绘制调用。
    const contextGeometry = [];
    for (const b of campus.context.buildings) {
      const g = extrudeFootprint(b, profileFor(b).height), color = new THREE.Color(profileFor(b).wall), colors = [];
      for (let i = 0; i < g.attributes.position.count; i++) colors.push(color.r, color.g, color.b);
      g.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3)); contextGeometry.push(g);
      await yieldToPage();
      if (disposed) { contextGeometry.forEach(part => part.dispose()); return; }
    }
    if (contextGeometry.length) {
      contextBuildings = new THREE.Mesh(mergeGeometries(contextGeometry), pencilMaterial({ vertexColors: true })); contextBuildings.castShadow = true; contextBuildings.receiveShadow = true;
      contextGeometry.forEach(g => g.dispose()); pencilEdge(contextBuildings, { opacity: .18, threshold: 42 }); scene.add(contextBuildings);
    }
    vegetation = createVegetation(campus); scene.add(vegetation); renderer.shadowMap.needsUpdate = true;
    locationMarker = new THREE.Mesh(new THREE.SphereGeometry(locationMarkerRadius, 16, 10), new THREE.MeshBasicMaterial({ color: locationBlue })); locationMarker.visible = false; scene.add(locationMarker);
    locationRing = new THREE.Mesh(new THREE.CircleGeometry(1, 48), new THREE.MeshBasicMaterial({ color: 0x77a5c6, transparent: true, opacity: .28, side: THREE.DoubleSide, depthWrite: false })); locationRing.rotation.x = -Math.PI / 2; locationRing.visible = false; scene.add(locationRing);
    headingCone = new THREE.Mesh(headingGeometry(), new THREE.MeshBasicMaterial({ color: locationBlue })); headingCone.castShadow = true; headingCone.visible = false; scene.add(headingCone);
    updateDeviceLocation();
    observer = new ResizeObserver(resizeViewport); observer.observe(host.value);
    renderer.domElement.addEventListener('pointerdown', e => { pointerStart = { x: e.clientX, y: e.clientY, time: performance.now() }; });
    renderer.domElement.addEventListener('pointerup', hit);
    sceneLayers = { scene, renderer, campus, meshes, contextBuildings, vegetation, surfaces, waters, roadMesh };
    await updatePresentation();
    if (disposed) return;
    if (presentation) camera.position.copy(initialTarget).add(new THREE.Vector3(...presentation.offset));
    await renderer.compileAsync(scene, camera);
    if (disposed) return;
    loading.value = false;
    if (props.selected) expand();
    else if (props.focusPoint) focusPlace();
    else if (props.deviceLocation) { centeredOnDevice = true; locate(); }
    if (props.startingView) {
      tween = null; centeredOnDevice = true;
      camera.position.fromArray(props.startingView.position); controls.target.fromArray(props.startingView.target);
      controls.update(); invalidate();
    }
    emit('ready'); invalidate();
  } catch (error) {
    storeysWorker?.dispose(); storeysWorker = null;
    if (!disposed) { console.error('校园 3D 地图初始化失败', error); failed.value = true; loading.value = false; }
  }
});
onBeforeUnmount(() => { disposed = true; presentation?.dispose(); restoreLocationBuilding(); storeysWorker?.dispose(); cancelAnimationFrame(frame); observer?.disconnect(); controls?.dispose(); if (scene) disposeGroup(scene); renderer?.dispose(); });
</script>

<template>
  <div ref="host" class="campus-scene" :data-building="selected || 'overview'" :data-floor="floor" :data-room="room || ''" :data-pan-target="panTarget" :data-model-id="modelIdentity" :data-model-progress="modelProgress">
    <div v-if="loading" class="scene-message" role="status">正在展开燕园…</div>
    <p v-if="presentationFailed && !failed" class="presentation-notice" role="status">地图外观未能加载，已显示基础三维地图。</p>
    <div v-if="failed" class="scene-message" role="alert">3D 地图未能加载。<br>可切换到 2D 地图继续浏览。</div>
    <template v-if="!failed">
      <div v-for="label in labels" v-show="label.visible && (selected || label.count || nearbyBuildings.some(b => b.id === label.id))" :key="label.id" class="label-anchor" :style="{ left: `${label.x}px`, top: `${label.y}px` }">
        <button v-sketch v-memo="[label.id, label.title, label.count, selected, floor, room]" class="scene-label sketch" :data-active-floor="selected && !label.room && label.floor === floor ? true : undefined" :class="{ 'floor-label': selected, current: selected && (label.room ? room === label.room : !room && label.floor === floor) }" :data-pencil="label.room ? (room === label.room ? 'mint' : undefined) : selected ? (!room && label.floor === floor ? 'blue' : undefined) : 'yellow'" :title="label.description || label.title" :aria-label="label.room ? `取消选择${label.term || '教室'} ${label.description || label.title}` : selected ? `查看 ${label.floor} 楼` : `展开${label.title}`" :aria-pressed="selected ? (label.room ? room === label.room : !room && label.floor === floor) : undefined" @click="chooseLabel(label)">
          <span>{{ label.title }}</span><small v-if="label.count && !selected">{{ label.count }}</small>
        </button>
      </div>
    </template>
  </div>
</template>

<style scoped>
.campus-scene { position: absolute; inset: 0; overflow: hidden; }
.campus-scene :deep(canvas) { display: block; width: 100%; height: 100%; touch-action: none; }
.scene-message { position: absolute; inset: 0; display: grid; place-content: center; text-align: center; font-size: 13px; line-height: 1.8; }
.presentation-notice { position: absolute; top: 54px; left: 16px; padding: 4px 8px; background: #fff5db; font-size: 12px; }
.label-anchor { position: absolute; z-index: 2; transform: translate(-50%, -100%); }
.scene-label { display: flex; align-items: center; gap: 4px; padding: 5px 8px; min-height: 32px; background: transparent; font-size: 11px; white-space: nowrap; }
.scene-label::after { content: ''; position: absolute; left: calc(50% - 3px); bottom: -4px; width: 4px; height: 4px; background: #ffdf32; border-right: 1px solid #53616b; border-bottom: 1px solid #53616b; transform: rotate(45deg); }
.scene-label small { background: #ffffff80; border-radius: 50%; padding: 1px 4px; font-size: 10px; }
.floor-label { background: transparent; padding: 5px 8px; min-height: 34px; font-size: 10px; }
.floor-label::after { background: #fbfaf4; }.floor-label.current::after { background: #b9d8f2; }
</style>
