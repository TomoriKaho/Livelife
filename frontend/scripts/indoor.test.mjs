import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { buildingIndoor, resolveIndoorLocation, indoorSources, floorGeometryCount, sceneRooms } from '../src/pages/map/indoor.ts';
import { insideFootprint } from '../src/pages/map/rings.mjs';

const catalog = JSON.parse(await readFile(new URL('../src/assets/maps/indoor.json', import.meta.url), 'utf8'));
const campus = JSON.parse(await readFile(new URL('../src/assets/maps/campus.json', import.meta.url), 'utf8'));
const second = campus.buildings.find(item => item.id === '240825557');

const floorLabels = [
  ['101', '102', '105', '106', '107', '109'],
  ['202', '203', '205', '206', '207', '210', '211'],
  ['301', '302', '304', '306', '307', '308', '309', '311', '313', '314', '315', '316', '317', '318', '319'],
  ['401', '402', '404', '405', '406', '407', '408', '410', '411', '412', '413', '414', '415', '416', '420', '421', '422', '423', '424', '425'],
  ['501', '503', '505', '506', '507', '508', '509', '510', '511', '512', '513', '514', '515', '516', '517', '518', '519', '521', '523', '524', '525', '526', '527', '528', '529', '530'],
];

test('all five aboveground floors retain the 74 source classrooms and historical scope', () => {
  const building = buildingIndoor(second);
  assert.equal(building.detail, 'room');
  assert.deepEqual(building.floors.map(item => item.level), [1, 2, 3, 4, 5]);
  assert.deepEqual(building.floors.map(floor => floor.rooms.map(room => room.label)), floorLabels);
  assert.equal(building.floors.flatMap(floor => floor.rooms).length, 74);
  assert.ok(building.floors.every(item => item.detail === 'room' && item.plan && item.sceneProjection));
  const [source] = indoorSources(building);
  assert.equal(source.publishedAt, '2007-09-08');
  assert.equal(source.currentVerified, false);
  assert.equal(source.imageSha256.length, 64);
  assert.equal(building.floors[0].plan.georeferenced, false);
  const ids = new Set();
  for (const entry of catalog.buildings) {
    assert.ok(campus.buildings.some(item => item.id === entry.buildingId));
    for (const floor of entry.floors) {
      assert.ok(!ids.has(floor.id)); ids.add(floor.id);
      for (const room of floor.rooms) {
        assert.ok(!ids.has(room.id)); ids.add(room.id);
        assert.ok(room.polygon.length >= 3);
        assert.ok(insideFootprint(room.labelPoint, { points: room.polygon }));
        for (const [x, y] of [...room.polygon, room.labelPoint]) {
          assert.ok(Number.isFinite(x) && Number.isFinite(y));
          assert.ok(x >= 0 && x <= floor.plan.viewBox[2] && y >= 0 && y <= floor.plan.viewBox[3]);
        }
      }
    }
  }
});

test('each registered classroom resolves to its own floor; non-classrooms stay unplaced', () => {
  for (const floor of buildingIndoor(second).floors) {
    for (const room of floor.rooms) {
      const position = resolveIndoorLocation(second, { room: room.label });
      assert.equal(position.floor.id, floor.id);
      assert.equal(position.room.id, room.id);
      assert.equal(resolveIndoorLocation(second, { room: room.label, floor: `${floor.level}F` }).room.id, room.id);
      assert.equal(resolveIndoorLocation(second, { room: room.label, floor: `${floor.level === 5 ? 1 : floor.level + 1}F` }).status, 'conflict');
    }
  }
  for (const room of ['201', '204', '208', '209', '303', '305', '312', '417', '419', '502', '520', '522']) {
    assert.equal(resolveIndoorLocation(second, { room }).status, 'building');
  }
});

test('room positions match curated aliases only, never infer a floor from room digits', () => {
  const position = resolveIndoorLocation(second, { room: '１０１' });
  assert.equal(position.room.label, '101');
  assert.equal(position.floor.level, 1);
  assert.equal(resolveIndoorLocation(second, { room: '208' }).status, 'building');
  assert.equal(resolveIndoorLocation(second, { room: '101/102' }).room, undefined);
  assert.equal(resolveIndoorLocation(second, { room: '101', floor: '二层' }).status, 'conflict');
  assert.equal(resolveIndoorLocation(second, { room: '101', floor: '二层' }).floor, undefined);
  assert.equal(resolveIndoorLocation(second, { room: '101', floor: '地下1层' }).room, undefined);
  assert.equal(resolveIndoorLocation(second, { room: '999', floor: '第二层' }).floor.level, 2);
  assert.equal(resolveIndoorLocation(second, { room: '101', floor: '一层' }).room.label, '101');
});

test('unverified building has no pretend floors; external appearance profiles cannot opt in', () => {
  assert.equal(buildingIndoor({ id: '444991872', levels: 4 }).floors.length, 0);
  assert.equal(buildingIndoor({ id: 'unknown' }).detail, 'building');
  for (const levels of [-1, 0, 1.5, 100000, NaN]) assert.equal(buildingIndoor({ id: 'unknown', levels }).floors.length, 0);
  const reported = { id: 'reported', levels: 3 };
  assert.equal(buildingIndoor(reported).detail, 'floor');
  assert.equal(resolveIndoorLocation(reported, { room: '301' }).floor, undefined);
  assert.equal(resolveIndoorLocation(reported, { floor: '三层' }).floor.level, 3);
  assert.equal(resolveIndoorLocation(reported, { floor: '地下三层' }).floor, undefined);
  assert.equal(resolveIndoorLocation({ id: 'tall', levels: 12 }, { floor: '十二层' }).floor.level, 12);
});

test('same room number cannot link an activity into another building', () => {
  const other = { id: 'different-building', levels: 5 };
  assert.equal(resolveIndoorLocation(other, { room: '101' }).room, undefined);
  assert.equal(resolveIndoorLocation(other, { room: '101' }).floor, undefined);
  assert.equal(resolveIndoorLocation(second, null).floor, undefined);
});

test('partial floor catalogs do not pretend to establish contiguous 3D levels', () => {
  const building = buildingIndoor(second);
  assert.equal(floorGeometryCount(building), 5);
  assert.equal(floorGeometryCount({ ...building, floorsComplete: false, floors: [building.floors[0]] }), 0);
  assert.equal(floorGeometryCount({ ...building, floors: [building.floors[2]] }), 0);
  assert.equal(floorGeometryCount({ ...building, floors: [building.floors[0], building.floors[2]] }), 0);
});

test('illustrative 3D rooms retain source identities and stay within the building', () => {
  for (const floor of buildingIndoor(second).floors) {
    const rooms = sceneRooms(second, floor.level);
    assert.deepEqual(rooms.map(room => room.id), floor.rooms.map(room => room.id));
    for (const room of rooms) {
      assert.ok(room.polygon.every(point => insideFootprint(point, second)));
      assert.ok(insideFootprint(room.labelPoint, second));
      for (const [index, point] of room.polygon.entries()) {
        const previous = room.polygon[(index + room.polygon.length - 1) % room.polygon.length];
        assert.ok(insideFootprint([(point[0]+previous[0])/2, (point[1]+previous[1])/2], second));
      }
    }
    assert.equal(floor.plan.georeferenced, false);
  }
  assert.deepEqual(sceneRooms(second, 6), []);
  assert.deepEqual(sceneRooms({ ...second, id: 'unregistered' }, 1), []);
  assert.deepEqual(sceneRooms({ ...second, points: [[0,0],[1,0],[1,1],[0,1],[0,0]] }, 1), []);
  assert.equal(buildingIndoor(second).floors[0].plan.georeferenced, false);
});
