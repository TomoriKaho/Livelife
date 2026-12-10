import * as THREE from 'three';

// The palette and motifs are drawn on an integer grid. Each surface repeats
// at its own scale in map metres, independent of zoom and screen density.
function stamp(size, brush) {
  const pixels = new Uint8Array(size * size * 4);
  function rect(x, y, w, h, color) {
    for (let j = y; j < y + h; j++) for (let i = x; i < x + w; i++) {
      const offset = (((j + size) % size) * size + (i + size) % size) * 4;
      pixels.set([color >> 16, (color >> 8) & 255, color & 255, 255], offset);
    }
  }
  brush(rect);
  const texture = new THREE.DataTexture(pixels, size, size);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  texture.magFilter = THREE.NearestFilter;
  texture.minFilter = THREE.LinearMipMapLinearFilter;
  texture.generateMipmaps = true;
  texture.needsUpdate = true;
  return texture;
}

function grass(base, dark, light, flowers) {
  return stamp(32, draw => {
    draw(0, 0, 32, 32, base);
    for (const [x, y] of [[2, 6], [13, 2], [23, 11], [6, 23], [20, 29], [29, 19]]) {
      draw(x, y, 3, 1, dark); draw(x, y + 1, 1, 2, light); draw(x + 2, y + 1, 1, 1, light);
    }
    if (flowers) {
      draw(11, 16, 1, 2, dark); draw(10, 18, 3, 1, 0xffefd5); draw(11, 19, 1, 1, 0xffc45f);
    }
  });
}

function courses(base, shade, glint, joint, width, height) {
  return stamp(32, draw => {
    draw(0, 0, 32, 32, base);
    for (let y = 0; y < 32; y += height) {
      draw(0, y, 32, 1, shade);
      for (let x = ((y / height) % 2) * width / 2; x < 32; x += width) {
        draw(x, y + 1, 1, height - 1, joint);
        draw(x + 1, y + height - 1, width - 2, 1, glint);
      }
    }
  });
}

export function createTiles() {
  return {
    ground: grass(0xafd575, 0x98c563, 0xc7e683, false),
    meadow: grass(0x85c65d, 0x69a851, 0xadde71, true),
    pitch: grass(0x8dc96a, 0x80bf64, 0x9ed77a, false),
    road: courses(0xf1d59c, 0xe2c28c, 0xfbe4b2, 0xdec18e, 16, 8),
    shore: courses(0xc5a770, 0x917f55, 0xe7ce92, 0xb69b69, 8, 8),
    water: stamp(32, draw => {
      draw(0, 0, 32, 32, 0x379ed3);
      for (const [x, y, w] of [[2, 4, 6], [18, 16, 8], [8, 25, 4], [28, 2, 3]]) {
        draw(x, y, w, 1, 0x65c4e6); draw(x + w - 1, y + 1, 3, 1, 0xace5ed);
        draw(x + 1, y - 1, w - 2, 1, 0x368fc4);
      }
    }),
    roof: courses(0xc66c48, 0x99503a, 0xe18a56, 0xb75d40, 8, 4),
    heritage: courses(0x56877a, 0x385e58, 0x79a18a, 0x4b746a, 8, 4),
    wall: courses(0xf1d7aa, 0xe2c399, 0xf7e3b8, 0xe6cda2, 16, 8),
    planks: courses(0xf4e4c8, 0xdac6a8, 0xf9ebd4, 0xe6d3b5, 16, 4),
  };
}

// One low-resolution mask follows the OSM shoreline. The lake mesh itself
// clips the outside half of each stroke, including the concave inlets.
export function createLakeMask(points) {
  const xs = points.map(([x]) => x), zs = points.map(([, z]) => z);
  const x = Math.min(...xs), z = Math.min(...zs);
  const width = Math.max(...xs) - x, depth = Math.max(...zs) - z;
  const scale = 384 / Math.max(width, depth);
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.ceil(width * scale)); canvas.height = Math.max(1, Math.ceil(depth * scale));
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#000'; ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.beginPath();
  points.forEach(([px, pz], index) => {
    const u = (px - x) / width * canvas.width, v = (pz - z) / depth * canvas.height;
    if (index) ctx.lineTo(u, v); else ctx.moveTo(u, v);
  });
  ctx.closePath(); ctx.lineJoin = 'round';
  for (const [metres, color] of [[15, '#660000'], [7, '#cc0000'], [3, '#ff0000']]) {
    ctx.strokeStyle = color; ctx.lineWidth = metres * scale; ctx.stroke();
  }
  const { data } = ctx.getImageData(0, 0, canvas.width, canvas.height);
  // Scatter a few lily pads in the outer shallows, away from open water.
  for (let v = 5; v < canvas.height - 4; v += 7) for (let u = 5; u < canvas.width - 4; u += 9) {
    if (data[(v * canvas.width + u) * 4] !== 102 || (u * 19 + v * 11) % 5 !== 0) continue;
    ctx.fillStyle = '#008800'; ctx.fillRect(u, v, 4, 2); ctx.fillRect(u + 1, v - 1, 2, 1);
    ctx.fillStyle = '#00ff00'; ctx.fillRect(u + 1, v, 2, 1);
  }
  const texture = new THREE.CanvasTexture(canvas);
  texture.flipY = false;
  texture.magFilter = THREE.NearestFilter;
  return { texture, bounds: new THREE.Vector4(x, z, width, depth) };
}
