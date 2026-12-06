import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { buildingIndoor, resolveIndoorLocation, indoorSources, floorGeometryCount, sceneRooms, indoorDisplayGroup, indoorFootprint } from '../src/pages/map/indoor.ts';
import { insideFootprint } from '../src/pages/map/rings.mjs';
import { ShapeUtils, Vector2 } from 'three';

const catalog = JSON.parse(await readFile(new URL('../src/assets/maps/indoor.json', import.meta.url), 'utf8'));
const campus = JSON.parse(await readFile(new URL('../src/assets/maps/campus.json', import.meta.url), 'utf8'));
const second = campus.buildings.find(item => item.id === '240825557');
const library = campus.buildings.find(item => item.id === 'r3249649');
const third = campus.buildings.find(item => item.id === '240825556');
const fourth = campus.buildings.find(item => item.id === '240825555');

test('third teaching retains the photographed main-wing rooms without the duplicate-number connected wing', () => {
  const interior = buildingIndoor(third);
  assert.equal(floorGeometryCount(interior), 5);
  assert.deepEqual(interior.floors.map(floor => floor.rooms.length), [7, 9, 9, 9, 9]);
  const [source] = indoorSources(interior);
  assert.equal(source.url, null);
  assert.equal(source.currentVerified, false);
  assert.deepEqual(source.images.map(image => image.floor), [1, 2, 3, 4, 5]);
  assert.ok(source.images.every(image => /^[a-f0-9]{64}$/.test(image.imageSha256)));
  for (const floor of interior.floors) {
    const suffixes = floor.level === 1 ? [1,3,4,5,6,7,8] : [1,2,3,4,5,6,7,8,10];
    assert.deepEqual(floor.rooms.map(room => room.label), suffixes.map(suffix => String(floor.level * 100 + suffix)));
    assert.equal(floor.plan.georeferenced, false);
    assert.deepEqual(sceneRooms(third, floor.level).map(room => room.id), floor.rooms.map(room => room.id));
    for (const room of floor.rooms) {
      assert.equal(resolveIndoorLocation(third, { room: room.label }).room.id, room.id);
      assert.equal(resolveIndoorLocation(third, { room: room.label, floor: `${floor.level === 5 ? 1 : 5}F` }).status, 'conflict');
      const suffix = Number(room.label) % 100;
      assert.equal(room.kind, [2,10].includes(suffix) ? 'room' : 'classroom');
    }
    // Odd classrooms face the even classrooms across the corridor, with numbers increasing to the left.
    const point = suffix => floor.rooms.find(room => Number(room.label) % 100 === suffix).labelPoint;
    assert.ok(point(7)[0] < point(5)[0] && point(5)[0] < point(3)[0] && point(3)[0] < point(1)[0]);
    assert.ok(point(8)[0] < point(6)[0] && point(6)[0] < point(4)[0]);
    assert.ok(point(4)[1] < point(1)[1]);
    assert.deepEqual(floor.features.map(feature => feature.kind), ['corridor','stairs','restroom','restroom','stairs','elevator']);
    for (const feature of floor.features) {
      assert.ok(insideFootprint(feature.labelPoint, { points: feature.polygon }));
      assert.ok(feature.polygon.every(([x,y]) => x >= 0 && y >= 0 && x <= floor.plan.viewBox[2] && y <= floor.plan.viewBox[3]));
    }
  }
  for (const room of ['102','110','309','311','409','411','509','511','999']) {
    assert.equal(resolveIndoorLocation(third, { room }).room, undefined);
  }
  assert.notEqual(resolveIndoorLocation(fourth, { room: '301' }).room.id, resolveIndoorLocation(third, { room: '301' }).room.id);
});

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
  assert.equal(buildingIndoor({ id: 'unverified' }).floors.length, 0);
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

test('library public spaces retain source regions and explicit east/west identities', () => {
  const interior = buildingIndoor(library);
  assert.equal(interior.roomTerm, '空间');
  assert.equal(floorGeometryCount(interior), 4);
  assert.deepEqual(interior.floors.map(floor => floor.label), ['L1', 'L2', 'L3', 'L4']);
  assert.deepEqual(interior.floors.map(floor => floor.rooms.length), [13, 7, 11, 5]);
  assert.equal(indoorSources(interior)[0].publishedAt, null);
  assert.equal(indoorSources(interior)[0].currentVerified, false);
  assert.equal(indoorSources(interior)[0].documentSha256.length, 64);
  for (const floor of interior.floors) for (const room of floor.rooms) {
    assert.ok(room.sourceRegionId.startsWith(`${floor.label}-`));
    assert.ok(['东区', '西区'].includes(room.zone));
    assert.notEqual(room.kind, 'classroom');
    assert.equal(resolveIndoorLocation(library, { room: room.label }).room?.id, room.id);
  }
  assert.equal(resolveIndoorLocation(library, { room: '419' }).status, 'building');
  assert.equal(resolveIndoorLocation(library, { room: 'D104' }).status, 'building');
  assert.equal(resolveIndoorLocation(library, { room: '和声厅' }).status, 'building');
  assert.equal(resolveIndoorLocation(library, { floor: 'M' }).floor, undefined);
});

test('library aliases match numbered and named spaces without guessing among shared names', () => {
  for (const [alias, code] of [['东区 Ｄ２０１','D201'],['西区201','201'],['北配楼D106','D106'],['科学报告厅','D106'],['艺术鉴赏厅','D112'],['哲学阅览室','201'],['台湾文献中心','409']]) {
    assert.equal(resolveIndoorLocation(library, { room: alias }).room.label, code);
  }
  const shared = resolveIndoorLocation(library, { room: '自然科学阅览厅' });
  assert.equal(shared.floor.level, 2);
  assert.equal(shared.room, undefined);
  assert.equal(resolveIndoorLocation(library, { room: '自然科学阅览室' }).floor.level, 2);
  assert.equal(resolveIndoorLocation(library, { room: '语言学文献室' }).room.label, '309');
  assert.equal(resolveIndoorLocation(library, { room: '历史学阅览室(中文)' }).room.label, '223');
  assert.equal(resolveIndoorLocation(library, { room: '文学阅览室（外文）' }).room, undefined);
  assert.equal(resolveIndoorLocation(library, { room: '研讨室' }).floor, undefined);
  assert.equal(resolveIndoorLocation(library, { room: '研讨室', floor: 'L4' }).room.label, '402');
  assert.equal(resolveIndoorLocation(library, { room: '研讨室', floor: 'L3' }).floor.level, 3);
  assert.equal(resolveIndoorLocation(library, { room: '研讨室', floor: 'L3' }).room, undefined);
  assert.equal(resolveIndoorLocation(library, { room: 'D106', floor: 'L2' }).status, 'conflict');
  assert.equal(resolveIndoorLocation(library, { room: '未知阅览室' }).room, undefined);
  assert.equal(resolveIndoorLocation(second, { room: '科学报告厅' }).room, undefined);
});

test('all 36 library spaces render in 3D without filling the OSM courtyards', () => {
  for (const floor of buildingIndoor(library).floors) {
    const rooms = sceneRooms(library, floor.level);
    assert.deepEqual(rooms.map(room => room.id), floor.rooms.map(room => room.id));
    assert.equal(floor.plan.georeferenced, false);
    for (const room of rooms) {
      assert.ok(insideFootprint(room.labelPoint, library));
      const triangles = ShapeUtils.triangulateShape(room.polygon.map(([x,y]) => new Vector2(x,y)), []);
      assert.ok(triangles.length > 0);
      for (const triangle of triangles) {
        const points = triangle.map(index => room.polygon[index]);
        const centroid = [0,1].map(axis => points.reduce((sum, point) => sum+point[axis],0)/3);
        assert.ok(insideFootprint(centroid, library), `${room.sourceRegionId} crosses a courtyard or outer edge`);
      }
    }
  }
});


test('fourth teaching only models the photographed 3F–5F wing and isolates duplicate room numbers', () => {
  const interior = buildingIndoor(fourth);
  assert.deepEqual(interior.floors.map(floor => floor.rooms.length), [0,0,9,9,9]);
  assert.equal(floorGeometryCount(interior), 5);
  assert.deepEqual(indoorDisplayGroup(third), [third.id, fourth.id]);
  assert.deepEqual(indoorDisplayGroup(fourth), [fourth.id, third.id]);
  assert.deepEqual(indoorDisplayGroup(second), [second.id]);
  for (const floor of interior.floors) {
    if (floor.level < 3) {
      assert.equal(floor.plan, undefined);
      assert.equal(floor.detail, 'floor');
      assert.deepEqual(sceneRooms(fourth, floor.level), []);
      continue;
    }
    assert.deepEqual(floor.rooms.map(room => room.label), [1,2,3,4,5,6,7,9,11].map(suffix => String(floor.level*100+suffix)));
    assert.equal(floor.rooms.filter(room => room.kind === 'classroom').length, 8);
    assert.deepEqual(sceneRooms(fourth, floor.level).map(room => room.id), floor.rooms.map(room => room.id));
    for (const room of floor.rooms) {
      assert.equal(resolveIndoorLocation(fourth, { room: room.label }).room.id, room.id);
      assert.equal(resolveIndoorLocation(fourth, { room: room.label, floor: '2F' }).status, 'conflict');
    }
    const point = suffix => floor.rooms.find(room => Number(room.label)%100 === suffix).labelPoint;
    assert.ok(point(6)[1] < point(4)[1] && point(4)[1] < point(2)[1]);
    assert.ok(point(11)[1] < point(9)[1] && point(9)[1] < point(7)[1] && point(7)[1] < point(5)[1] && point(5)[1] < point(3)[1] && point(3)[1] < point(1)[1]);
    assert.ok(point(2)[0] < point(1)[0]);
    assert.equal(resolveIndoorLocation(fourth, { room: String(floor.level*100+8) }).room, undefined);
  }
  assert.equal(resolveIndoorLocation(fourth, { room: '201' }).room, undefined);
  assert.equal(resolveIndoorLocation(third, { room: '311' }).room, undefined);
});


test('science teaching photographs establish four floors and 62 numbered spaces without the adjacent building', () => {
  const raw = campus.buildings.find(building => building.id === '444991872');
  const building = indoorFootprint(raw), interior = buildingIndoor(building);
  assert.equal(floorGeometryCount(interior), 4);
  assert.deepEqual(interior.floors.map(floor => floor.rooms.length), [9,17,18,18]);
  const expected = [[102,103,104,105,106,107,108,109,111], Array.from({length:17},(_,i)=>201+i), Array.from({length:18},(_,i)=>301+i), Array.from({length:18},(_,i)=>402+i)];
  assert.equal(raw.holes.length, 0);
  assert.equal(building.holes.length, 1);
  assert.deepEqual(indoorFootprint(building).holes, building.holes);
  const [source] = indoorSources(interior);
  assert.equal(source.images.length, 5);
  assert.ok(source.images.every(image => /^[a-f0-9]{64}$/.test(image.imageSha256)));
  for (const [index, floor] of interior.floors.entries()) {
    assert.deepEqual(floor.rooms.map(room => room.label), expected[index].map(String));
    assert.equal(floor.plan.georeferenced, false);
    const rooms = sceneRooms(raw, floor.level);
    assert.deepEqual(rooms.map(room => room.id), floor.rooms.map(room => room.id));
    for (const room of floor.rooms) {
      assert.equal(resolveIndoorLocation(raw, { room: room.label }).room.id, room.id);
      assert.equal(resolveIndoorLocation(raw, { room: room.label, floor: `${floor.level===4?1:4}F` }).status, 'conflict');
    }
    for (const room of rooms) {
      const triangles = ShapeUtils.triangulateShape(room.polygon.map(([x,y]) => new Vector2(x,y)), []);
      for (const triangle of triangles) {
        const centroid = [0,1].map(axis => triangle.reduce((sum,i)=>sum+room.polygon[i][axis],0)/3);
        assert.ok(insideFootprint(centroid, building), `${room.label} crosses the courtyard`);
      }
    }
  }
  assert.equal(interior.floors.flatMap(floor=>floor.rooms).filter(room=>room.kind==='classroom').length, 58);
  for (const number of [104,105,205,217]) assert.equal(resolveIndoorLocation(raw,{room:String(number)}).room.kind,'room');
  for (const number of [101,110,112,401,420,501]) assert.equal(resolveIndoorLocation(raw,{room:String(number)}).room,undefined);
  assert.equal(resolveIndoorLocation(raw,{room:'201控制间'}).room,undefined);
  assert.equal(resolveIndoorLocation({id:'adjacent-science-one'},{room:'301'}).room,undefined);
  const room = code => resolveIndoorLocation(raw,{room:String(code)}).room;
  assert.ok(room(107).polygon.length > 4 && room(109).polygon.length > 4 && room(207).polygon.length > 4 && room(410).polygon.length > 4);
  assert.ok(room(216).labelPoint[0] < room(214).labelPoint[0]);
  assert.ok(room(318).labelPoint[0] < room(312).labelPoint[0]);
  assert.ok(room(419).labelPoint[0] < room(412).labelPoint[0]);
});
