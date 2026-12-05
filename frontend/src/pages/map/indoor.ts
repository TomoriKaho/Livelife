import catalog from '../../assets/maps/indoor.json' with { type: 'json' };
import { insideFootprint } from './rings.mjs';

export interface IndoorRoom {
  id: string; label: string; aliases: string[]; kind: string;
  polygon: number[][]; labelPoint: number[];
}
export interface IndoorFloor {
  id: string; level: number; label: string; detail: string; sourceIds: string[];
  rooms: IndoorRoom[];
  plan?: { viewBox: number[]; coordinateSystem: string; precision: string; georeferenced: boolean;
    sourceOrigin?: number[]; sourceScale?: number };
  sceneProjection?: { kind: string; matrix: number[] };
}
export interface IndoorBuilding {
  buildingId: string; detail: string; coverage: string; note: string;
  sourceIds: string[]; floors: IndoorFloor[]; floorsComplete?: boolean;
}
type Building = { id: string; levels?: number | null };
const normalized = (value: string) => value.normalize('NFKC').trim().toUpperCase();

// External geometry profiles and demo venues do not establish real floor identities.
export function buildingIndoor(building: Building): IndoorBuilding {
  const configured = catalog.buildings.find(item => item.buildingId === building.id);
  if (configured) return configured;
  const count = building.levels;
  const known = Number.isInteger(count) && count! > 0 && count! <= 64;
  return {
    buildingId: building.id, detail: known ? 'floor' : 'building',
    coverage: known ? 'reported' : 'unknown', sourceIds: [], floorsComplete: known,
    note: known ? '楼层编号依据离线 OSM 的地上层数记录，层高为外观近似，室内布局未采集；不含地下层或夹层。' : '尚无可核对的楼层资料，仅展示建筑外观与关联活动。',
    floors: known ? Array.from({ length: count! }, (_, index) => ({
      id: `${building.id}:floor:${index + 1}`, level: index + 1, label: `${index + 1}F`,
      detail: 'floor', sourceIds: [], rooms: [],
    })) : [],
  };
}

const chinese = ['零', '一', '二', '三', '四', '五', '六', '七', '八', '九', '十'];
function chineseNumber(number: number) {
  return number <= 10 ? chinese[number] : (number < 20 ? '十' : chinese[Math.floor(number / 10)] + '十') + (number % 10 ? chinese[number % 10] : '');
}
function matchesFloor(value: string, floor: IndoorFloor) {
  const label = normalized(value);
  const names = [String(floor.level), floor.level > 0 && floor.level < 100 ? chineseNumber(floor.level) : undefined].filter(Boolean);
  return label === normalized(floor.label) || names.some(name =>
    [name + 'F', name + '层', name + '楼', '第' + name + '层', '第' + name + '楼'].includes(label));
}

export function resolveIndoorLocation(building: Building, resolution?: { room?: string | null; floor?: string | null } | null) {
  const interior = buildingIndoor(building);
  const explicitFloor = resolution?.floor;
  const floor = explicitFloor ? interior.floors.find(item => matchesFloor(explicitFloor, item)) : undefined;
  const room = resolution?.room ? normalized(resolution.room) : '';
  const matches = interior.floors.flatMap(item => item.rooms
    .filter(candidate => candidate.aliases.some(alias => normalized(alias) === room))
    .map(candidate => ({ floor: item, room: candidate })));
  // Conflicting/unknown explicit floors cannot be overridden by a room-number guess.
  if (matches.length === 1 && (!explicitFloor || floor?.id === matches[0]!.floor.id)) {
    return { floor: matches[0]!.floor, room: matches[0]!.room, status: 'room' };
  }
  return { floor: matches.length ? undefined : floor, room: undefined, status: matches.length ? 'conflict' : floor ? 'floor' : 'building' };
}

export function indoorSources(interior: IndoorBuilding) {
  return catalog.sources.filter(source => interior.sourceIds.includes(source.id));
}

// A partial or specially numbered catalog cannot establish all vertical slice heights.
// Its registered floors still work in the independent indoor panel.
export function floorGeometryCount(interior: IndoorBuilding) {
  return interior.floorsComplete && interior.floors.every((floor, index) => floor.level === index + 1) ? interior.floors.length : 0;
}

export function sceneRooms(building: Building & { points: number[][]; holes?: number[][][] }, level: number) {
  const floor = buildingIndoor(building).floors.find(item => item.level === level);
  const projection = floor?.sceneProjection;
  if (!floor || projection?.kind !== 'illustrative' || projection.matrix.length !== 6 || !projection.matrix.every(Number.isFinite)) return [];
  const [a, b, c, d, e, f] = projection.matrix as [number, number, number, number, number, number];
  const project = ([x, y]: number[]) => [a * x! + b * y! + c, d * x! + e * y! + f];
  return floor.rooms.flatMap(room => {
    const polygon = room.polygon.map(project), labelPoint = project(room.labelPoint);
    // No automatic bounding-box fit for new buildings or rooms outside this mapping.
    return polygon.every(point => insideFootprint(point, building)) ? [{ ...room, polygon, labelPoint }] : [];
  });
}
