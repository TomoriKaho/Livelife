import * as THREE from 'three';
import { createLakeMask, createTiles } from './tiles.mjs';
import { createGrove } from './grove.mjs';

const repeatMetres = { ground: 18, meadow: 15, pitch: 18, road: 7, shore: 6, water: 25, roof: 8, heritage: 7, wall: 6, planks: 8 };
const facade = `
  vec3 base = diffuseColor.rgb;
  if (min(base.r, min(base.g, base.b)) > .84) {
    // Pale blue glass and a two-tone reflection inside the original frames.
    float reflection = step(.78, fract((plane.x + plane.y) * .41));
    diffuseColor.rgb = mix(vec3(.16,.38,.43), vec3(.30,.56,.59), reflection);
  } else if (base.g > base.r * 1.35) {
    diffuseColor.rgb = texture2D(roofTile, plane / 7.0).rgb;
  } else if (base.r > .76 && base.g > .48 && base.b < .18) {
    diffuseColor.rgb = texel;
  } else {
    diffuseColor.rgb = mix(vec3(.14,.072,.038), vec3(.53,.33,.17), base.r) * (.85 + .15 * texel);
  }`;

function installTile(material, kind, tiles, mask, sill) {
  const tile = kind === 'lake' ? 'water' : ['facade', 'storey', 'context'].includes(kind) ? 'wall' : kind;
  let color = 'diffuseColor.rgb = texel;';
  if (kind === 'facade') color = facade;
  if (kind === 'storey') color = facade + 'if (n.y < .5 && tilePoint.y < .7) diffuseColor.rgb = sillColor;';
  if (kind === 'context') color = 'diffuseColor.rgb = n.y > .8 ? texture2D(roofTile, plane / 8.0).rgb : texel;';
  if (kind === 'planks') color = 'diffuseColor.rgb *= texel;';
  if (kind === 'lake') color = `
    vec2 shore = texture2D(lakeMask, (plane - lakeBounds.xy) / lakeBounds.zw).rg;
    diffuseColor.rgb = mix(texel, texel * vec3(1.2,1.55,.94) + vec3(.08,.11,.0), shore.r);
    if (shore.g > .35) diffuseColor.rgb = mix(vec3(.21,.49,.12), vec3(.61,.76,.18), step(.75,shore.g));`;
  const previousCompile = material.onBeforeCompile, previousKey = material.customProgramCacheKey;
  material.onBeforeCompile = shader => {
    shader.uniforms.pixelTile = { value: tiles[tile] };
    shader.uniforms.roofTile = { value: kind === 'context' ? tiles.roof : tiles.heritage };
    if (sill) {
      shader.uniforms.sillColor = { value: sill };
      shader.fragmentShader = 'uniform vec3 sillColor;\n' + shader.fragmentShader;
    }
    if (mask) {
      shader.uniforms.lakeMask = { value: mask.texture };
      shader.uniforms.lakeBounds = { value: mask.bounds };
      shader.fragmentShader = 'uniform sampler2D lakeMask; uniform vec4 lakeBounds;\n' + shader.fragmentShader;
    }
    shader.vertexShader = 'varying vec3 tilePoint; varying vec3 tileNormal;\n' + shader.vertexShader
      .replace('#include <begin_vertex>', '#include <begin_vertex>\ntilePoint = position; tileNormal = normal;');
    shader.fragmentShader = 'varying vec3 tilePoint; varying vec3 tileNormal; uniform sampler2D pixelTile; uniform sampler2D roofTile;\n' + shader.fragmentShader
      .replace('#include <color_fragment>', `#include <color_fragment>
        vec3 n = abs(normalize(tileNormal));
        vec2 plane = n.y > max(n.x,n.z) ? tilePoint.xz : (n.x > n.z ? tilePoint.zy : tilePoint.xy);
        vec3 texel = texture2D(pixelTile, plane / ${repeatMetres[tile].toFixed(1)}).rgb;
        ${color}`)
      .replace('#include <opaque_fragment>', 'outgoingLight = mix(diffuseColor.rgb, outgoingLight, .54);\n#include <opaque_fragment>');
  };
  material.customProgramCacheKey = () => 'yanyuan-pixel-' + kind;
  material.needsUpdate = true;
  return () => {
    material.onBeforeCompile = previousCompile; material.customProgramCacheKey = previousKey;
    material.needsUpdate = true;
  };
}

// Fit both the roof and the lowest deck using the camera's usable portrait
// or landscape frustum. The margin leaves room for the map controls/labels.
function floorView(points, height, target, camera) {
  const back = new THREE.Vector3(.72, .79, 1.2).normalize();
  const right = new THREE.Vector3().crossVectors(camera.up, back).normalize();
  const up = new THREE.Vector3().crossVectors(back, right);
  const tanV = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
  const tanH = tanV * camera.aspect;
  let distance = 0;
  const delta = new THREE.Vector3();
  for (const [x, z] of points) for (const y of [0, height]) {
    delta.set(x, y, z).sub(target);
    const extent = Math.max(Math.abs(delta.dot(right)) / (tanH * .77), Math.abs(delta.dot(up)) / (tanV * .74));
    distance = Math.max(distance, delta.dot(back) + extent);
  }
  return target.clone().addScaledVector(back, distance);
}

export function createPresentation({ scene, renderer, campus, meshes, contextBuildings, vegetation, surfaces, waters, roadMesh }) {
  const tiles = createTiles(), grove = createGrove(campus);
  const restores = new Map(), lakeMasks = [], sills = new Map();
  function paint(mesh, kind, mask) {
    if (!mesh?.isMesh) return;
    const material = mesh.material;
    if (material.map || restores.has(material)) return;
    const sill = kind === 'storey' ? new THREE.Color('#9a744e') : null;
    if (sill) sills.set(mesh, sill);
    restores.set(material, installTile(material, kind, tiles, mask, sill));
  }
  function decorateInterior(interior) {
    interior.traverse(object => paint(object, 'planks'));
  }
  for (const { mesh, kind } of surfaces) paint(mesh, kind);
  paint(roadMesh, 'road');
  for (const { group, footprint } of waters) {
    const [surface, bank] = group.children;
    if (footprint.name === '未名湖') {
      const mask = createLakeMask(footprint.points);
      lakeMasks.push(mask); paint(surface, 'lake', mask);
    } else paint(surface, 'water');
    paint(bank, 'shore');
  }
  paint(contextBuildings, 'context');
  for (const model of meshes.values()) {
    for (const level of model.userData.storeys || []) {
      if (level.userData.interior) decorateInterior(level.userData.interior);
      paint(level.userData.shell, 'storey');
    }
    const heritage = ['gate', 'traditional', 'library', 'hall'].includes(model.userData.profile.style);
    for (const part of model.children) {
      const kind = part.userData.role === 'roof' ? (heritage ? 'heritage' : 'roof') : 'facade';
      part.traverse(object => paint(object, kind));
    }
  }
  const originalTrees = vegetation.children.map(child => [child, child.visible]);
  for (const [child] of originalTrees) child.visible = false;
  vegetation.add(grove.group);
  const background = scene.background, fog = scene.fog;
  scene.background = new THREE.Color(0xc4e7d9);
  scene.fog = new THREE.Fog(0xc4e7d9, 550, 1750);
  const pixelRatio = renderer.getPixelRatio();
  renderer.setPixelRatio(Math.min(pixelRatio, 1));
  renderer.shadowMap.needsUpdate = true;
  return {
    offset: [114, 186, 145],
    floorView,
    decorateInterior,
    highlightFloor(item, active, selectedRoom) {
      item.slab.material.color.set(active ? '#f7d595' : '#dfbc83');
      item.slab.children[0].material.color.set(active ? '#156a55' : '#73533a');
      sills.get(item.level.userData.shell)?.set(active ? '#298365' : '#9a744e');
      for (const room of item.rooms) {
        room.visible = true;
        room.material.color.set(room === selectedRoom ? '#36b296' : active ? '#ffdc89' : '#f2dcac');
        room.position.y = room === selectedRoom ? .72 : .48;
      }
    },
    dispose() {
      for (const undo of restores.values()) undo();
      for (const texture of Object.values(tiles)) texture.dispose();
      for (const mask of lakeMasks) mask.texture.dispose();
      grove.dispose();
      for (const [child, visible] of originalTrees) child.visible = visible;
      scene.background = background; scene.fog = fog;
      renderer.setPixelRatio(pixelRatio);
      renderer.shadowMap.needsUpdate = true;
    },
  };
}
