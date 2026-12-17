import * as THREE from 'three';
import { treeLayout } from '../../../pages/map/landscape.mjs';

// Rows run from the crown to the roots. Transparent corners and the dark
// silhouette keep trees legible against both the stone paths and the water.
const crowns = [
  [
    '.........333..........',
    '.......335553.........',
    '.....3356555533.......',
    '....355665554453......',
    '...35566554444443.....',
    '..3555544555454443....',
    '..3555445665554433....',
    '.355544566555544443...',
    '.355455555544444443...',
    '35544555444665544443..',
    '35444444556655544333..',
    '34445544555554444323..',
    '.3455554555444443223..',
    '.3444444444444332223..',
    '..33444334443332223...',
    '...233333343322223....',
    '....2222333222223.....',
    '......222112223.......',
    '.......87118..........',
    '........8778..........',
    '........8178..........',
    '.......881778.........',
  ],
  [
    '........33333.........',
    '......335655533.......',
    '.....35566555543......',
    '....3555554555443.....',
    '...355544565545543....',
    '..35554556554545543...',
    '..35545555445544543...',
    '.3554455544555445443..',
    '.3544455445554444543..',
    '.3544454435544434543..',
    '35443454435444334543..',
    '35443454335443334543..',
    '34433444334433323443..',
    '34332344334332323343..',
    '3433.2343233323.2343..',
    '.33..2333223213..233..',
    '.3....23.821783...23..',
    '.......3..8178.....3..',
    '..........8178........',
    '..........8178........',
    '.........881778.......',
  ],
];

function treeTexture(rows) {
  const palette = [0, 0x8e623d, 0x254d43, 0x337057, 0x4a965a, 0x78b855, 0xb4d96a, 0xb48049, 0x624b37];
  const size = 32, data = new Uint8Array(size * size * 4);
  rows.forEach((row, y) => [...row].forEach((code, x) => {
    if (code === '.') return;
    const c = palette[Number(code)];
    data.set([c >> 16, (c >> 8) & 255, c & 255, 255], ((rows.length - 1 - y) * size + x + 6) * 4);
  }));
  const texture = new THREE.DataTexture(data, size, size);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.magFilter = THREE.NearestFilter;
  texture.minFilter = THREE.LinearMipMapLinearFilter;
  texture.generateMipmaps = true;
  texture.needsUpdate = true;
  return texture;
}

const layouts = new WeakMap();
export function createGrove(campus) {
  if (!layouts.has(campus)) layouts.set(campus, treeLayout(campus));
  const layout = layouts.get(campus);
  const group = new THREE.Group();
  const quad = new THREE.PlaneGeometry(1, 1).translate(0, .5, 0);
  const transform = new THREE.Matrix4();
  crowns.forEach((rows, variant) => {
    const trees = layout.filter(tree => Number(tree.willow) === variant);
    const material = new THREE.MeshBasicMaterial({ map: treeTexture(rows), alphaTest: .37 });
    material.onBeforeCompile = shader => {
      shader.vertexShader = shader.vertexShader.replace('#include <project_vertex>', `
        vec4 mvPosition = modelViewMatrix * vec4(instanceMatrix[3].xyz, 1.0);
        mvPosition.xy += position.xy * vec2(instanceMatrix[0].x, instanceMatrix[1].y);
        gl_Position = projectionMatrix * mvPosition;
      `);
    };
    const mesh = new THREE.InstancedMesh(quad, material, trees.length);
    trees.forEach((tree, index) => {
      const [x, z] = tree.point;
      transform.makeScale(tree.size * 4.1, tree.height * 32 / rows.length, 1).setPosition(x, .25, z);
      mesh.setMatrixAt(index, transform);
      mesh.setColorAt(index, new THREE.Color().setRGB(.86 + .14 * tree.shade, .88 + .12 * tree.shade, .8 + .2 * tree.shade));
    });
    mesh.frustumCulled = false;
    group.add(mesh);
  });
  return {
    group,
    dispose() {
      group.removeFromParent();
      for (const mesh of group.children) {
        mesh.material.map.dispose(); mesh.material.dispose(); mesh.dispose();
      }
      quad.dispose();
    },
  };
}
