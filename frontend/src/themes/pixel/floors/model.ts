import campus from '../../../assets/maps/campus.json';
import { buildingIndoor, indoorSources, sceneRooms } from '../../../pages/map/indoor';

const building = campus.buildings.find(item => item.id === '240825557')!;
const interior = buildingIndoor(building);
export const floors = interior.floors;
export const sources = indoorSources(interior);
export const footprint = building.points.slice(0, -1);
const west = Math.min(...footprint.map(point => point[0]));
const north = Math.min(...footprint.map(point => point[1]));

export function project(point: number[], height = 0) {
  const east = point[0] - west;
  const south = point[1] - north;
  return [Math.round(136 + east * 1.42 - south * .78), Math.round(215 + east * .30 + south * .34 - height)];
}
export const polygon = (ring: number[][]) => ring.map(point => point.join(',')).join(' ');
export const deck = polygon(footprint.map(point => project(point)));
export const models = floors.map(floor => ({
  floor,
  rooms: sceneRooms(building, floor.level).map(room => ({
    id: room.id, shape: polygon(room.polygon.map(point => project(point))),
  })),
}));

function lerp(start: number[], end: number[], fraction: number) {
  return start.map((value, index) => value + fraction * (end[index] - value));
}

export const facades = footprint.flatMap((start, index) => {
  const end = footprint[(index + 1) % footprint.length];
  const first = project(start), last = project(end);
  if (last[0] >= first[0]) return [];
  const face = (left: number[], right: number[], top: number, bottom: number) =>
    polygon([project(left, top), project(right, top), project(right, bottom), project(left, bottom)]);
  const count = Math.floor(Math.hypot(end[0] - start[0], end[1] - start[1]) / 8);
  const windows = Array.from({ length: count }, (_, windowIndex) => {
    const near = lerp(start, end, (windowIndex + .16) / count);
    const far = lerp(start, end, (windowIndex + .72) / count);
    return { frame: face(near, far, -2, -8), glass: face(near, lerp(near, far, .65), -3, -6) };
  });
  return [{ wall: face(start, end, 0, -11), sill: face(start, end, -9, -11),
    light: end[1] < start[1], depth: (first[1] + last[1]) / 2, windows }];
}).sort((first, second) => first.depth - second.depth);
