import { buildingIndoor, indoorFootprint, sceneRooms } from '../../../pages/map/indoor';

export type AtlasBuilding = { id: string; name: string; levels?: number | null; points: number[][]; holes?: number[][][] };
export const polygon = (ring: number[][]) => ring.map(point => point.join(',')).join(' ');

function lerp(start: number[], end: number[], fraction: number) {
  return start.map((value, index) => value + fraction * (end[index] - value));
}

// Normalize ring winding so visible walls face the viewer for both the
// exterior and courtyards, regardless of the OSM member order.
function wallRing(points: number[][], exterior: boolean) {
  const ring = [...points];
  if (ring[0][0] === ring.at(-1)![0] && ring[0][1] === ring.at(-1)![1]) ring.pop();
  const area = ring.reduce((sum, a, index) => {
    const b = ring[(index + 1) % ring.length];
    return sum + a[0] * b[1] - a[1] * b[0];
  }, 0);
  return (area > 0) === exterior ? ring : ring.reverse();
}

export function createFloorModel(building: AtlasBuilding) {
  const footprint = indoorFootprint(building);
  const rings = [wallRing(footprint.points, true), ...(footprint.holes || []).map(hole => wallRing(hole, false))];
  const iso = ([x, z]: number[]) => [x * 1.42 - z * .78, x * .30 + z * .34];
  const outline = rings[0].map(iso);
  const xs = outline.map(p => p[0]), ys = outline.map(p => p[1]);
  const width = Math.max(...xs) - Math.min(...xs), height = Math.max(...ys) - Math.min(...ys);
  const scale = Math.min(228 / Math.max(1, width), 58 / Math.max(1, height));
  const cx = Math.min(...xs) + width / 2, cy = Math.min(...ys) + height / 2;
  function project(point: number[], lift = 0) {
    const [x, y] = iso(point);
    return [Math.round(170 + (x - cx) * scale), Math.round(239 + (y - cy) * scale - lift)];
  }
  const deck = rings.map(ring => 'M' + ring.map(p => project(p).join(',')).join('L') + 'Z').join(' ');
  const models = buildingIndoor(building).floors.map(floor => ({
    floor,
    rooms: sceneRooms(footprint, floor.level).map(room => ({
      id: room.id, shape: polygon(room.polygon.map(point => project(point))),
    })),
  }));
  const facades = rings.flatMap(ring => ring.flatMap((start, index) => {
    const end = ring[(index + 1) % ring.length];
    const first = project(start), last = project(end);
    if (last[0] >= first[0]) return [];
    const face = (left: number[], right: number[], top: number, bottom: number) =>
      polygon([project(left, top), project(right, top), project(right, bottom), project(left, bottom)]);
    const count = Math.floor(Math.hypot(last[0] - first[0], last[1] - first[1]) / 9);
    const windows = Array.from({ length: count }, (_, i) => {
      const near = lerp(start, end, (i + .16) / count), far = lerp(start, end, (i + .72) / count);
      return { frame: face(near, far, -2, -8), glass: face(near, lerp(near, far, .65), -3, -6) };
    });
    return [{ wall: face(start, end, 0, -11), sill: face(start, end, -9, -11),
      light: end[1] < start[1], depth: (first[1] + last[1]) / 2, windows }];
  })).sort((a, b) => a.depth - b.depth);
  return { deck, models, facades };
}
