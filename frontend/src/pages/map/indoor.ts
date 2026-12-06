import catalog from '../../assets/maps/indoor.json' with { type: 'json' };
import { insideFootprint } from './rings.mjs';

export interface IndoorRoom {
  id: string; label: string; aliases: string[]; kind: string;
  name?: string; zone?: string; sourceRegionId?: string;
  polygon: number[][]; labelPoint: number[];
}
export interface IndoorFloor {
  id: string; level: number; label: string; detail: string; sourceIds: string[];
  rooms: IndoorRoom[];
  features?: { kind: string; label: string; polygon: number[][]; labelPoint: number[] }[];
  plan?: { viewBox: number[]; coordinateSystem: string; precision: string; georeferenced: boolean;
    sourceOrigin?: number[]; sourceScale?: number; displayMinWidth?: number; caption?: string; coverageNote?: string };
  sceneProjection?: { kind: string; matrix: number[]; xStops?: number[][]; yStops?: number[][] };
}
export interface IndoorBuilding {
  buildingId: string; detail: string; coverage: string; note: string;
  sourceIds: string[]; floors: IndoorFloor[]; floorsComplete?: boolean;
  roomTerm?: string;
  connectedBuildings?: { buildingId: string; label: string }[];
  sceneCourtyards?: number[][][];
}

// Only explicitly documented, reciprocal building links form a display group.
export function indoorDisplayGroup(building: Building) {
  return [building.id, ...(buildingIndoor(building).connectedBuildings || [])
    .filter(link => buildingIndoor({ id: link.buildingId }).connectedBuildings?.some(back => back.buildingId === building.id))
    .map(link => link.buildingId)];
}
type Building = { id: string; levels?: number | null };
type FootprintBuilding = Building & { points: number[][]; holes?: number[][][] };

// Curated diagram openings are display geometry, never edits to the OSM snapshot.
export function indoorFootprint<T extends FootprintBuilding>(building: T): T {
  const courtyards = buildingIndoor(building).sceneCourtyards;
  if (!courtyards?.length) return building;
  const holes = [...(building.holes || [])];
  for (const ring of courtyards) {
    if (ring.length < 4 || !ring.every(point => point.length === 2 && point.every(Number.isFinite) && insideFootprint(point, { points: building.points }))) continue;
    if (!holes.some(hole => JSON.stringify(hole) === JSON.stringify(ring))) holes.push(ring.map(point => [...point]));
  }
  return { ...building, holes };
}
const normalized = (value: string) => value.normalize('NFKC').replace(/\s+/g, '').toUpperCase();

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
  const candidates = explicitFloor ? matches.filter(match => match.floor.id === floor?.id) : matches;
  if (candidates.length === 1) {
    return { floor: candidates[0]!.floor, room: candidates[0]!.room, status: 'room' };
  }
  if (matches.length && explicitFloor && !candidates.length) return { floor: undefined, room: undefined, status: 'conflict' };
  // A shared name can establish a common registered floor, but never select one room arbitrarily.
  const sharedFloor = candidates.length && candidates.every(match => match.floor.id === candidates[0]!.floor.id) ? candidates[0]!.floor : undefined;
  const knownFloor = floor || sharedFloor;
  return { floor: knownFloor, room: undefined, status: knownFloor ? 'floor' : 'building' };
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
  building = indoorFootprint(building);
  const floor = buildingIndoor(building).floors.find(item => item.level === level);
  const projection = floor?.sceneProjection;
  if (!floor || !projection || !['illustrative', 'illustrative-grid'].includes(projection.kind) || projection.matrix.length !== 6 || !projection.matrix.every(Number.isFinite)) return [];
  const validStops = (stops?: number[][]) => !!stops && stops.length >= 2 && stops.every((stop, index) =>
    stop.length === 2 && stop.every(Number.isFinite) && (!index || stop[0]! > stops[index - 1]![0]!));
  if (projection.kind === 'illustrative-grid' && (!validStops(projection.xStops) || !validStops(projection.yStops))) return [];
  const interpolate = (value: number, stops: number[][]) => {
    const index = stops.findIndex((stop, index) => index < stops.length - 1 && value >= stop[0]! && value <= stops[index + 1]![0]!);
    if (index < 0) return NaN;
    const [from, to] = [stops[index]!, stops[index + 1]!];
    return from[1]! + (value - from[0]!) / (to[0]! - from[0]!) * (to[1]! - from[1]!);
  };
  const [a, b, c, d, e, f] = projection.matrix as [number, number, number, number, number, number];
  const project = ([sourceX, sourceY]: number[]) => {
    const x = projection.kind === 'illustrative-grid' ? interpolate(sourceX!, projection.xStops!) : sourceX!;
    const y = projection.kind === 'illustrative-grid' ? interpolate(sourceY!, projection.yStops!) : sourceY!;
    return [a * x + b * y + c, d * x + e * y + f];
  };
  return floor.rooms.flatMap(room => {
    const polygon = room.polygon.map(project), labelPoint = project(room.labelPoint);
    // Explicit mappings must keep edges and enclosed courtyards clear too.
    const samples = polygon.flatMap((point, index) => {
      const previous = polygon[(index + polygon.length - 1) % polygon.length]!;
      return [point, ...[.25, .5, .75].map(t => [point[0]! * t + previous[0]! * (1 - t), point[1]! * t + previous[1]! * (1 - t)])];
    });
    const coversCourtyard = building.holes?.some(hole => hole.some(point => insideFootprint(point, { points: polygon })));
    return !coversCourtyard && [labelPoint, ...samples].every(point => point.every(Number.isFinite) && insideFootprint(point, building))
      ? [{ ...room, polygon, labelPoint }] : [];
  });
}
