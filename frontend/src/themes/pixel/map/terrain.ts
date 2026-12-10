import campus from '../../../assets/maps/campus.json';
import { planBounds, intersectsPlan } from '../../../pages/map/plan-view.mjs';

type Bounds = { left: number; right: number; top: number; bottom: number };
const shape = (points: number[][], close: boolean, holes: number[][][] = []) => {
  const path = new Path2D();
  for (const ring of [points, ...holes]) {
    if (!ring.length) continue;
    path.moveTo(ring[0][0], ring[0][1]);
    for (const point of ring.slice(1)) path.lineTo(point[0], point[1]);
    if (close) path.closePath();
  }
  return { path, box: planBounds(points) };
};

const greens = [...campus.context.green, ...campus.green].map(item => ({ ...shape(item.points, true), pitch: item.kind === 'pitch' }));
const lakes = [...campus.context.water, ...campus.water].map(item => shape(item.points, true));
const roads = campus.context.roads.map(item => ({ ...shape(item.points, false), width: item.width }));
const buildings = [...campus.context.buildings, ...campus.buildings].map((item, index) => ({
  ...shape(item.points, true, item.holes), id: item.id, background: index < campus.context.buildings.length,
}));
const trees = [...campus.trees.map(tree => tree.point), ...campus.treeRows.flatMap(row => row.points)];
let meadow: CanvasPattern | null = null;
function meadowPattern(ctx: CanvasRenderingContext2D) {
  if (meadow) return meadow;
  const tile = document.createElement('canvas'); tile.width = 96; tile.height = 80;
  const ink = tile.getContext('2d');
  if (!ink) return '#9fbf69';
  ink.fillStyle = '#aac66f'; ink.fillRect(0, 0, 96, 80);
  for (const [left, top, size] of [[7,9,1],[59,5,.8],[41,46,1.15],[74,54,.8],[11,57,.72]]) {
    ink.save(); ink.translate(left, top); ink.scale(size, size);
    ink.fillStyle = '#93af62'; ink.fillRect(2,16,16,4);
    ink.fillStyle = '#846443'; ink.fillRect(7,12,4,7);
    ink.fillStyle = '#3e6f48'; ink.fillRect(1,7,15,8); ink.fillRect(4,3,10,14);
    ink.fillStyle = '#5f924c'; ink.fillRect(2,6,11,7); ink.fillRect(5,1,7,12);
    ink.fillStyle = '#94b957'; ink.fillRect(5,3,4,4); ink.fillRect(3,7,3,3);
    ink.restore();
  }
  ink.fillStyle = '#c7d97d'; ink.fillRect(31,19,4,2); ink.fillRect(58,37,4,2);
  ink.fillStyle = '#e4af83'; ink.fillRect(21,37,3,3); ink.fillRect(27,41,2,2);
  meadow = ctx.createPattern(tile,'repeat');
  return meadow || '#aac66f';
}

export function drawTerrain(ctx: CanvasRenderingContext2D, bounds: Bounds, scale: number, selected?: string | null) {
  const visible = (box: Bounds, pad = 0) => intersectsPlan(box, bounds, pad);
  ctx.fillStyle = '#c0ce80';
  ctx.fillRect(bounds.left, bounds.top, bounds.right - bounds.left, bounds.bottom - bounds.top);
  for (const item of greens) if (visible(item.box)) {
    ctx.fillStyle = item.pitch ? '#8cba79' : meadowPattern(ctx); ctx.fill(item.path, 'evenodd');
  }
  for (const lake of lakes) if (visible(lake.box)) {
    ctx.lineWidth = 5; ctx.strokeStyle = '#82ac78'; ctx.stroke(lake.path);
    ctx.fillStyle = '#58b3c4'; ctx.fill(lake.path);
    ctx.save(); ctx.clip(lake.path); ctx.fillStyle = '#a1dad1';
    for (let row = Math.floor(Math.max(lake.box.top, bounds.top) / 22); row * 22 < Math.min(lake.box.bottom, bounds.bottom); row++)
      for (let column = Math.floor(Math.max(lake.box.left, bounds.left) / 34); column * 34 < Math.min(lake.box.right, bounds.right); column++)
        ctx.fillRect(column * 34 + (row % 2) * 7, row * 22, 6, 1.5);
    ctx.restore();
  }
  for (const color of ['#b29e72', '#f6e4b3']) {
    ctx.strokeStyle = color; ctx.lineCap = 'round';
    for (const road of roads) if (visible(road.box, road.width + 2)) {
      ctx.lineWidth = road.width + (color === '#b29e72' ? 2 : 0); ctx.stroke(road.path);
    }
  }
  for (const tree of trees) {
    const [east, south] = tree;
    if (east < bounds.left - 6 || east > bounds.right + 6 || south < bounds.top - 6 || south > bounds.bottom + 6) continue;
    ctx.fillStyle = '#6c653d'; ctx.fillRect(east - 1, south - 2, 2, 4);
    ctx.fillStyle = '#487852'; ctx.fillRect(east - 4, south - 7, 8, 6);
    ctx.fillStyle = '#77a55b'; ctx.fillRect(east - 3, south - 9, 5, 6);
  }
  for (const building of buildings) if (visible(building.box, 4)) {
    ctx.save(); ctx.translate(1.5, building.background ? 2 : 3.5); ctx.fillStyle = '#916b49'; ctx.fill(building.path, 'evenodd'); ctx.restore();
    ctx.fillStyle = building.background ? '#c8b893' : '#ca8460'; ctx.fill(building.path, 'evenodd');
    if (!building.background && scale > .36) {
      ctx.save(); ctx.clip(building.path, 'evenodd'); ctx.fillStyle = '#dca077';
      const { left, top, right, bottom } = building.box;
      for (let stripe = top + 3; stripe < bottom; stripe += 6) ctx.fillRect(left, stripe, right - left, 1.2);
      const wide = right-left >= bottom-top;
      ctx.fillStyle = '#995d413d';
      ctx.fillRect(wide ? left : (left+right)/2, wide ? (top+bottom)/2 : top, right-left, bottom-top);
      ctx.fillStyle = '#edb883';
      if (wide) ctx.fillRect(left, (top+bottom)/2, right-left, 1.5);
      else ctx.fillRect((left+right)/2, top, 1.5, bottom-top);
      ctx.restore();
    }
    ctx.lineWidth = (selected === building.id ? 3 : .8) / scale;
    ctx.strokeStyle = selected === building.id ? '#095f49' : building.background ? '#a49072' : '#815c43'; ctx.stroke(building.path);
  }
}
