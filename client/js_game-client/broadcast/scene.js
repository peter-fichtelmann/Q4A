// Static world of the broadcast view: renderer, lights, grass, markings and a cheap stadium.
// Game (x, y) maps to three.js (x, height, z = y); the camera can be turned all the way
// around, so every side has boards and seats.
import * as THREE from './three.js';
import { Config } from '../config.js';

// Colors and widths of the top-down pitch (rendering.js); the thin lines are a little wider
// here because they are seen at an angle.
const LINE_COLOR = 0x000000;
const LINE_WIDTH = 0.1;
const BOUNDARY_COLOR = 0x641111;
const BOUNDARY_WIDTH = 0.27;
const LINE_HEIGHT = 0.01;
const BOARD_OFFSET = 6;
const SKY_COLOR = 0xa9bccb;

// Slow devices: once the average frame takes longer than SLOW_FRAME, the picture gets cheaper
// one level at a time (never dearer again, so it does not flicker between two levels).
const QUALITY = [
  { pixelRatio: 2, shadowEvery: 1 },
  { pixelRatio: 1.25, shadowEvery: 2 },
  { pixelRatio: 1, shadowEvery: 2 },
  { pixelRatio: 0.75, shadowEvery: 3 },
];
const SLOW_FRAME = 0.021;       // s
const FRAME_TIME_TAU = 1.0;     // s, averaging of the frame time
const QUALITY_WAIT = 2.5;       // s between two steps, and before the first (loading stutters)

export function createScene(canvas) {
  const L = Config.PITCH_LENGTH;
  const W = Config.PITCH_WIDTH;

  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.shadowMap.enabled = true;
  // r185 deprecates PCFSoftShadowMap (falls back with a warning); PCF plus shadow.radius is the soft path.
  renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.shadowMap.autoUpdate = false; // see draw()
  const maxAniso = renderer.capabilities.getMaxAnisotropy();

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(SKY_COLOR);
  // The far apron and stand fade into the sky instead of ending hard.
  scene.fog = new THREE.Fog(SKY_COLOR, 110, 240);

  addLights(scene, L, W);
  addGround(scene, L, W, maxAniso);
  addMarkings(scene, L, W);
  addBoards(scene, L, W);
  addStand(scene, L, W, maxAniso);

  let size = { width: 1, height: 1 };
  let level = 0;
  let frameTime = 1 / 60;
  let sinceStep = 0;
  let frameCount = 0;

  function applySize() {
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, QUALITY[level].pixelRatio));
    renderer.setSize(size.width, size.height, false);
  }

  function resize(width, height) {
    size = { width, height };
    applySize();
  }

  /** Render one frame. `dt`: seconds since the last one, 0 while the game is paused. */
  function draw(camera, dt) {
    if (dt > 0) {
      frameTime += (dt - frameTime) * (1 - Math.exp(-dt / FRAME_TIME_TAU));
      sinceStep += dt;
      if (frameTime > SLOW_FRAME && sinceStep > QUALITY_WAIT && level < QUALITY.length - 1) {
        level += 1;
        sinceStep = 0;
        applySize();
      }
    }
    // Sun shadows that lag a frame behind are not noticed, and they cost nearly a second scene.
    renderer.shadowMap.needsUpdate = frameCount % QUALITY[level].shadowEvery === 0;
    frameCount += 1;
    renderer.render(scene, camera);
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

  return { renderer, scene, resize, draw, dispose, quality: () => ({ level, frameTime }) };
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
  const hw = LINE_WIDTH / 2;
  const hb = BOUNDARY_WIDTH / 2;
  // Centre line and keeper zone lines, full width, ending under the boundary.
  const lines = [L / 2, Config.KEEPER_ZONE_X, L - Config.KEEPER_ZONE_X].map((x) => [x - hw, 0, x + hw, W]);
  addFlatQuads(scene, lines, LINE_COLOR, LINE_HEIGHT);
  // Boundary rectangle, centred on the pitch edge.
  addFlatQuads(scene, [
    [-hb, -hb, L + hb, hb],
    [-hb, W - hb, L + hb, W + hb],
    [-hb, hb, hb, W - hb],
    [L - hb, hb, L + hb, W - hb],
  ], BOUNDARY_COLOR, LINE_HEIGHT * 1.5);
}

/** Rectangles [x0, z0, x1, z1] painted on the grass, as one mesh. */
function addFlatQuads(scene, quads, color, h) {
  const positions = [];
  const normals = [];
  const indices = [];
  for (const [x0, z0, x1, z1] of quads) {
    const base = positions.length / 3;
    positions.push(x0, h, z0, x0, h, z1, x1, h, z1, x1, h, z0);
    for (let i = 0; i < 4; i++) normals.push(0, 1, 0);
    // Counter-clockwise seen from above, so the face points up.
    indices.push(base, base + 1, base + 2, base, base + 2, base + 3);
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute('normal', new THREE.Float32BufferAttribute(normals, 3));
  geo.setIndex(indices);
  const mat = new THREE.MeshLambertMaterial({
    color,
    polygonOffset: true,
    polygonOffsetFactor: -2,
    polygonOffsetUnits: -2,
  });
  const mesh = new THREE.Mesh(geo, mat);
  mesh.receiveShadow = true;
  freeze(mesh);
  scene.add(mesh);
}

function addBoards(scene, L, W) {
  // Advertising strip around the pitch, one instanced draw call.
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
  for (const z of [farZ, zEnd]) {
    for (let i = 0; i < farCount; i++) {
      segments.push({ x: x0 + (i + 0.5) * farSeg, z, len: farSeg, alongX: true });
    }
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

function addStand(scene, L, W, maxAniso) {
  // A stepped bowl around the boards: risers face the pitch, treads face up. The same profile
  // is swept along all four sides and mitred at the corners.
  const tiers = 12;
  const tread = 0.9;
  const riser = 0.45;
  const start = BOARD_OFFSET + 2; // m from the pitch edge to the first riser
  const uRepeat = 12; // metres of crowd per texture width
  const vPerMetre = 0.25; // textures per metre of profile: the 8 rows of crowdTexture() every 4 m

  const seats = { positions: [], normals: [], uvs: [], indices: [] };
  const wall = { positions: [], normals: [], uvs: [], indices: [] };

  // Sides as (corner, corner, outward direction), each corner given by its pitch corner and
  // the way it moves outward; ordered so that the faces below look at the pitch.
  const sides = [
    { a: [0, 0, -1, -1], b: [L, 0, 1, -1], out: [0, -1] },
    { a: [L, 0, 1, -1], b: [L, W, 1, 1], out: [1, 0] },
    { a: [L, W, 1, 1], b: [0, W, -1, 1], out: [0, 1] },
    { a: [0, W, -1, 1], b: [0, 0, -1, -1], out: [-1, 0] },
  ];

  /** One strip of the profile, from (offset d0, height y0) to (d1, y1), around the bowl. */
  function strip(target, d0, y0, d1, y1, v0, v1) {
    const flat = y0 === y1;
    for (const { a, b, out } of sides) {
      const base = target.positions.length / 3;
      const corner = (c, d, y) => target.positions.push(c[0] + c[2] * d, y, c[1] + c[3] * d);
      corner(a, d0, y0); corner(b, d0, y0); corner(b, d1, y1); corner(a, d1, y1);
      const along = Math.abs(b[0] - a[0]) + Math.abs(b[1] - a[1]);
      const u = (d, end) => (end ? along + d : -d) / uRepeat;
      target.uvs.push(u(d0, 0), v0, u(d0, 1), v0, u(d1, 1), v1, u(d1, 0), v1);
      for (let i = 0; i < 4; i++) target.normals.push(flat ? 0 : -out[0], flat ? 1 : 0, flat ? 0 : -out[1]);
      target.indices.push(base, base + 1, base + 2, base, base + 2, base + 3);
    }
  }

  let y = 0;
  let d = start;
  let v = 0;
  for (let i = 0; i < tiers; i++) {
    strip(seats, d, y, d, y + riser, v, v + riser * vPerMetre);
    y += riser; v += riser * vPerMetre;
    strip(seats, d, y, d + tread, y, v, v + tread * vPerMetre);
    d += tread; v += tread * vPerMetre;
  }
  // The back wall closes the stand off against the sky.
  strip(wall, d, y, d, y + 4, 0, 1);

  function addMesh({ positions, normals, uvs, indices }, material) {
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
    geo.setAttribute('normal', new THREE.Float32BufferAttribute(normals, 3));
    geo.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
    geo.setIndex(indices);
    const mesh = new THREE.Mesh(geo, material);
    freeze(mesh);
    scene.add(mesh);
  }
  // Single-sided on purpose: from a low camera outside the bowl the near side stays invisible.
  addMesh(seats, new THREE.MeshLambertMaterial({ map: crowdTexture(maxAniso) }));
  addMesh(wall, new THREE.MeshLambertMaterial({ color: 0x4a4f5a }));
}
