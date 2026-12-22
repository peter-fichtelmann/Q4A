// Static world of the broadcast view: renderer, lights, grass, markings and a cheap stadium.
// Game (x, y) maps to three.js (x, height, z = y); the camera looks from the +z side.
import * as THREE from './three.js';
import { Config } from '../config.js';

const LINE_WIDTH = 0.12;
const LINE_HEIGHT = 0.01;
const BOARD_OFFSET = 6;
const SKY_COLOR = 0xa9bccb;

export function createScene(canvas) {
  const L = Config.PITCH_LENGTH;
  const W = Config.PITCH_WIDTH;

  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.shadowMap.enabled = true;
  // r185 deprecates PCFSoftShadowMap (falls back with a warning); PCF plus shadow.radius is the soft path.
  renderer.shadowMap.type = THREE.PCFShadowMap;
  const maxAniso = renderer.capabilities.getMaxAnisotropy();

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(SKY_COLOR);
  // The far apron and stand fade into the sky instead of ending hard.
  scene.fog = new THREE.Fog(SKY_COLOR, 110, 240);

  addLights(scene, L, W);
  addGround(scene, L, W, maxAniso);
  addMarkings(scene, L, W);
  addBoards(scene, L, W);
  addStand(scene, L, maxAniso);

  function resize(width, height) {
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(width, height, false);
  }

  function dispose() {
    const seen = new Set();
    scene.traverse((obj) => {
      if (obj.geometry && !seen.has(obj.geometry)) { seen.add(obj.geometry); obj.geometry.dispose(); }
      const mats = Array.isArray(obj.material) ? obj.material : (obj.material ? [obj.material] : []);
      for (const mat of mats) {
        if (seen.has(mat)) continue;
        seen.add(mat);
        if (mat.map) mat.map.dispose();
        mat.dispose();
      }
      if (obj.isInstancedMesh) obj.dispose();
      if (obj.isLight && obj.shadow && obj.shadow.map) obj.shadow.map.dispose();
    });
    renderer.dispose();
  }

  return { renderer, scene, resize, dispose };
}

function freeze(obj) {
  obj.updateMatrix();
  obj.matrixAutoUpdate = false;
}

function addLights(scene, L, W) {
  scene.add(new THREE.HemisphereLight(0xdfeeff, 0x3d5a2a, 1.4));

  // Sun at the far-left, so shadows fall toward camera-right and the near side.
  const sun = new THREE.DirectionalLight(0xfff3dd, 2.2);
  const target = new THREE.Object3D();
  target.position.set(L / 2, 0, W / 2);
  sun.position.set(L / 2 - 22, 50, W / 2 - 16);
  sun.target = target;
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  // Pitch plus margin seen from any light direction fits within its half-diagonal.
  const half = 0.5 * Math.hypot(L + 8, W + 8);
  const cam = sun.shadow.camera;
  cam.left = -half; cam.right = half; cam.top = half; cam.bottom = -half;
  cam.near = 1;
  cam.far = sun.position.distanceTo(target.position) + half + 10;
  cam.updateProjectionMatrix();
  sun.shadow.bias = -0.0005;
  sun.shadow.normalBias = 0.03;
  sun.shadow.radius = 3;
  scene.add(sun);
  scene.add(target);
  freeze(target);
}

function makeCanvas(width, height) {
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  return canvas;
}

function colorTexture(canvas, maxAniso) {
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  // The camera views the grass at a glancing angle: anisotropy keeps the stripes crisp.
  tex.anisotropy = maxAniso;
  return tex;
}

function speckle(ctx, width, height, count, alpha) {
  for (let i = 0; i < count; i++) {
    const light = Math.random() < 0.5;
    ctx.fillStyle = light ? 'rgba(255,255,255,' + alpha + ')' : 'rgba(0,0,0,' + alpha + ')';
    ctx.fillRect(Math.random() * width, Math.random() * height, 2, 2);
  }
}

function addGround(scene, L, W, maxAniso) {
  // Mowing stripes across x: a whole number of ~5 m bands so both ends match.
  const bands = Math.max(2, Math.round(L / 5));
  const canvas = makeCanvas(1024, 512);
  const ctx = canvas.getContext('2d');
  for (let i = 0; i < bands; i++) {
    ctx.fillStyle = (i % 2 === 0) ? '#1d7f12' : '#18700e';
    const x0 = Math.floor(i * canvas.width / bands);
    const x1 = Math.floor((i + 1) * canvas.width / bands);
    ctx.fillRect(x0, 0, x1 - x0, canvas.height);
  }
  speckle(ctx, canvas.width, canvas.height, 14000, 0.06);
  const grassTex = colorTexture(canvas, maxAniso);

  const grass = new THREE.Mesh(
    new THREE.PlaneGeometry(L, W),
    new THREE.MeshLambertMaterial({ map: grassTex })
  );
  grass.rotation.x = -Math.PI / 2;
  grass.position.set(L / 2, 0, W / 2);
  grass.receiveShadow = true;
  freeze(grass);
  scene.add(grass);

  // Far larger, slightly darker surround so the camera never sees a void.
  const apronMargin = 90;
  const apron = new THREE.Mesh(
    new THREE.PlaneGeometry(L + 2 * apronMargin, W + 2 * apronMargin),
    new THREE.MeshLambertMaterial({ color: 0x145a0d })
  );
  apron.rotation.x = -Math.PI / 2;
  apron.position.set(L / 2, -0.02, W / 2);
  apron.receiveShadow = true;
  freeze(apron);
  scene.add(apron);
}

function addMarkings(scene, L, W) {
  const positions = [];
  const normals = [];
  const indices = [];
  const h = LINE_HEIGHT;
  function quad(x0, z0, x1, z1) {
    const base = positions.length / 3;
    positions.push(x0, h, z0, x0, h, z1, x1, h, z1, x1, h, z0);
    for (let i = 0; i < 4; i++) normals.push(0, 1, 0);
    // Counter-clockwise seen from above, so the face points up.
    indices.push(base, base + 1, base + 2, base, base + 2, base + 3);
  }
  const hw = LINE_WIDTH / 2;
  // Boundary rectangle, centred on the pitch edge.
  quad(-hw, -hw, L + hw, hw);
  quad(-hw, W - hw, L + hw, W + hw);
  quad(-hw, hw, hw, W - hw);
  quad(L - hw, hw, L + hw, W - hw);
  // Centre line and keeper zone lines, full width.
  for (const x of [L / 2, Config.KEEPER_ZONE_X, L - Config.KEEPER_ZONE_X]) {
    quad(x - hw, hw, x + hw, W - hw);
  }

  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute('normal', new THREE.Float32BufferAttribute(normals, 3));
  geo.setIndex(indices);
  const mat = new THREE.MeshLambertMaterial({
    color: 0xf4f4f4,
    polygonOffset: true,
    polygonOffsetFactor: -2,
    polygonOffsetUnits: -2,
  });
  const lines = new THREE.Mesh(geo, mat);
  lines.receiveShadow = true;
  freeze(lines);
  scene.add(lines);
}

function addBoards(scene, L, W) {
  // Advertising strip: far sideline plus both end lines, one instanced draw call.
  const colors = ['#2f4a6d', '#6d2f3a', '#3c5f45', '#b8b2a3', '#4f4f57', '#8a6a33'];
  const segLen = 4;
  const height = 1;
  const depth = 0.15;
  const segments = [];
  const farZ = -BOARD_OFFSET;
  const x0 = -BOARD_OFFSET;
  const x1 = L + BOARD_OFFSET;
  const zEnd = W + BOARD_OFFSET;
  const farCount = Math.ceil((x1 - x0) / segLen);
  const farSeg = (x1 - x0) / farCount;
  for (let i = 0; i < farCount; i++) {
    segments.push({ x: x0 + (i + 0.5) * farSeg, z: farZ, len: farSeg, alongX: true });
  }
  const endCount = Math.ceil((zEnd - farZ) / segLen);
  const endSeg = (zEnd - farZ) / endCount;
  for (const x of [x0, x1]) {
    for (let i = 0; i < endCount; i++) {
      segments.push({ x, z: farZ + (i + 0.5) * endSeg, len: endSeg, alongX: false });
    }
  }

  const geo = new THREE.BoxGeometry(1, height, depth);
  const mat = new THREE.MeshLambertMaterial({ color: 0xffffff });
  const boards = new THREE.InstancedMesh(geo, mat, segments.length);
  const m = new THREE.Matrix4();
  const q = new THREE.Quaternion();
  const up = new THREE.Vector3(0, 1, 0);
  const pos = new THREE.Vector3();
  // Slight gap between boards so they read as separate panels.
  const scale = new THREE.Vector3();
  const color = new THREE.Color();
  segments.forEach((s, i) => {
    q.setFromAxisAngle(up, s.alongX ? 0 : Math.PI / 2);
    pos.set(s.x, height / 2, s.z);
    scale.set(s.len - 0.08, 1, 1);
    m.compose(pos, q, scale);
    boards.setMatrixAt(i, m);
    boards.setColorAt(i, color.set(colors[(i * 7 + 3) % colors.length]));
  });
  boards.instanceMatrix.needsUpdate = true;
  if (boards.instanceColor) boards.instanceColor.needsUpdate = true;
  boards.castShadow = true;
  freeze(boards);
  scene.add(boards);
}

function crowdTexture(maxAniso) {
  const canvas = makeCanvas(512, 256);
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#3a3c44';
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  const shirts = ['#c9c9c9', '#7a2b2b', '#2b4a7a', '#d8b04a', '#2f6b3a', '#5a5a5a', '#9a5ac8', '#e08a3a', '#1e1e22'];
  const skins = ['#e0b18f', '#b9835e', '#7a4f33', '#f1cfb3'];
  // Rows of seated people: a shirt blob with a head above it.
  const rows = 8;
  const rowH = canvas.height / rows;
  for (let r = 0; r < rows; r++) {
    for (let x = 0; x < canvas.width; x += 6 + Math.random() * 4) {
      if (Math.random() < 0.12) continue;
      const y = r * rowH + rowH * 0.45 + Math.random() * 3;
      ctx.fillStyle = shirts[Math.floor(Math.random() * shirts.length)];
      ctx.fillRect(x, y, 6, rowH * 0.45);
      ctx.fillStyle = skins[Math.floor(Math.random() * skins.length)];
      ctx.fillRect(x + 1.5, y - 4, 3.5, 4);
    }
  }
  const tex = colorTexture(canvas, maxAniso);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  return tex;
}

function addStand(scene, L, maxAniso) {
  // One stepped strip behind the far boards: risers face the camera, treads face up.
  const tiers = 12;
  const tread = 0.9;
  const riser = 0.45;
  const zFront = -BOARD_OFFSET - 2;
  const xA = -45;
  const xB = L + 45;
  const uRepeat = 12; // metres of crowd per texture width
  const vPerMetre = 0.25; // eight texture rows per 32 m of profile ~ one row per tier

  const positions = [];
  const normals = [];
  const uvs = [];
  const indices = [];
  let v = 0;
  function face(p0, p1, normal, len) {
    // p0/p1: [y, z] at the start and end of the profile segment, swept along x.
    const base = positions.length / 3;
    positions.push(xA, p0[0], p0[1], xB, p0[0], p0[1], xB, p1[0], p1[1], xA, p1[0], p1[1]);
    for (let i = 0; i < 4; i++) normals.push(normal[0], normal[1], normal[2]);
    const uA = xA / uRepeat;
    const uB = xB / uRepeat;
    const v1 = v + len * vPerMetre;
    uvs.push(uA, v, uB, v, uB, v1, uA, v1);
    v = v1;
    indices.push(base, base + 1, base + 2, base, base + 2, base + 3);
  }
  let y = 0;
  let z = zFront;
  for (let i = 0; i < tiers; i++) {
    face([y, z], [y + riser, z], [0, 0, 1], riser);
    y += riser;
    face([y, z], [y, z - tread], [0, 1, 0], tread);
    z -= tread;
  }

  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute('normal', new THREE.Float32BufferAttribute(normals, 3));
  geo.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
  geo.setIndex(indices);
  const stand = new THREE.Mesh(geo, new THREE.MeshLambertMaterial({ map: crowdTexture(maxAniso) }));
  freeze(stand);
  scene.add(stand);

  // Back wall and roof edge close the stand off against the sky.
  const wallH = 4;
  const wall = new THREE.Mesh(
    new THREE.BoxGeometry(xB - xA, y + wallH, 0.5),
    new THREE.MeshLambertMaterial({ color: 0x4a4f5a })
  );
  wall.position.set((xA + xB) / 2, (y + wallH) / 2, z - 0.25);
  freeze(wall);
  scene.add(wall);
}
