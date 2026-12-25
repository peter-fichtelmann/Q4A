// Heads of the player figures: face, hair and headband. Everything that tells one from another is
// drawn from random distributions that are seeded with the hash of the room's and the player's id.
// Every client and every 3D view therefore shows the same head without anything being sent.
//
// A head is one smooth surface on which nose, cheeks and chin are soft bumps, with lidded eyes,
// brows, lips, ears and a hair shell. All of it is merged into one mesh with vertex colours, in two
// levels: a coarse one, and a fine one whose eyelids blink for heads that are large in the picture.
// Lengths in this file are in head units (half a head is about 1 wide); HEAD_SCALE makes them metres.
import * as THREE from './three.js';

/** Metres per head unit. */
export const HEAD_SCALE = 0.145;

// --- Distributions ------------------------------------------------------------------------
// [mean, spread]: bell-shaped, never further than `spread` from the mean. Head units and rad.
const FACE_WIDTH = [1, 0.06];          // of the whole head, relative
const FACE_LENGTH = [1, 0.05];
const JAW_WIDTH = [0.05, 0.05];
const CHIN_DEPTH = [0.075, 0.035];
const CHEEKS = [0.045, 0.02];
const EYE_SPACING = [0.37, 0.025];     // from the middle of the face
const EYE_Y = [0.02, 0.02];
const EYE_WIDTH = [1.05, 0.09];        // relative
const EYE_LENGTH = [1.05, 0.07];
const EYE_LID = [0.5, 0.07];           // rad the upper lid is open
const EYE_TILT = [0.02, 0.07];         // outer corners up
const NOSE_WIDTH = [1, 0.28];          // relative
const NOSE_LENGTH = [0.21, 0.05];      // from the bridge to the tip
const NOSE_DEPTH = [0.15, 0.035];
const EAR_WIDTH = [0.13, 0.03];
const EAR_LENGTH = [0.2, 0.045];
const EAR_OUT = [0.12, 0.1];           // rad away from the head at the top
const MOUTH_WIDTH = [0.3, 0.05];       // half of it
const MOUTH_Y = [-0.56, 0.03];
const MOUTH_RISE = [0.045, 0.022];     // the corners: from almost neutral to a slight smile
const LIP_THICKNESS = [1, 0.35];       // relative
const BROW_Y = [0.263, 0.01];
const BROW_ARCH = [0.022, 0.014];
const BROW_PEAK = [0.59, 0.08];        // where along the brow it is highest
const BROW_TILT = [0, 0.014];
const BROW_THICKNESS = [0.036, 0.01];
const BROW_LENGTH = [0.35, 0.035];
const BROW_START = [0.185, 0.025];     // from the middle of the face
const BROW_UNEVEN = [0, 0.005];

// [value, weight]
const SKIN_TONES = [
  ['#f3d3b6', 1], ['#efc6a4', 1], ['#deb07c', 1], ['#b97a45', 1], ['#85502f', 1], ['#643c25', 1],
];
const IRIS_COLOURS = [
  ['#7a4a28', 50], ['#4f86b8', 22], ['#5c8a62', 16], ['#7d8a86', 12],
];
// No hair in the colour of a headband (white, black, keeper green), or roles are hard to tell apart.
const HAIR_COLOURS = [
  ['#5a3820', 4], ['#4e2f1b', 4], ['#6b4224', 3], ['#9a4a28', 2], ['#b98a48', 2], ['#d9ae62', 2],
];
const DYED_SHARE = 1 / 6; // of the players, instead of a natural colour: 2 of 12 on average
const DYED_COLOURS = [
  ['#2f6fd6', 1], ['#ee5fa7', 1], ['#8a4fd0', 1], ['#24a5cf', 1],
];
const HAIR_STYLES = [['short', 4], ['curly', 3], ['bob', 2], ['bun', 3]];
// ------------------------------------------------------------------------------------------

// Half axes of the head.
const A = 0.98;
const B = 1.12;
const C = 0.95;
const EYE_RADIUS = 0.2;
const BAND_BOTTOM = 0.47;
const BAND_TOP = 0.93;
const BROW_SHADE = '#2a1609';
const LASH_SHADE = '#1c100a';
const LIP_COLOUR = '#b8483f';
const LIP_LINE = '#5a1a16';

// Segments: [around, top to bottom] of the closed surfaces, and of the small parts.
const FINE = { head: [72, 56], hair: [96, 64], ball: [20, 14], cap: 20, along: 20, around: 8, details: true };
const COARSE = { head: [30, 24], hair: [28, 20], ball: [8, 6], cap: 8, along: 7, around: 4, details: false };
// Height of the picture = 2, so 1.5 / 9 is a head 9 m away in the view through a player's eyes.
const FINE_FROM = 0.17;
const COARSE_BELOW = 0.14;

// Blinking (s).
const BLINK_PERIOD = 4.6;
const BLINK_TIME = 0.1;

const X_AXIS = new THREE.Vector3(1, 0, 0);
const Z_AXIS = new THREE.Vector3(0, 0, 1);

const vec = (x, y, z) => new THREE.Vector3(x, y, z);
const gauss = (x, y, cx, cy, sx, sy) => Math.exp(-(((x - cx) / sx) ** 2 + ((y - cy) / sy) ** 2));
const list = (n, f) => Array.from({ length: n }, (_, i) => f(i / (n - 1)));

function smooth(from, to, x) {
  const t = Math.min(1, Math.max(0, (x - from) / (to - from)));
  return t * t * (3 - 2 * t);
}

function mix(colour, other, share) {
  return new THREE.Color(colour).lerp(new THREE.Color(other), share);
}

/** Random numbers in [0, 1) from a 32 bit seed (mulberry32). */
function randomFrom(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), a | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Everything that tells one head from another. */
export function drawFeatures(seed) {
  const random = randomFrom(seed);
  const bell = ([mean, spread]) => mean + spread * ((random() + random() + random()) / 1.5 - 1);
  const pick = (options) => {
    let left = random() * options.reduce((sum, option) => sum + option[1], 0);
    for (const [value, weight] of options) {
      left -= weight;
      if (left < 0) return value;
    }
    return options[0][0];
  };
  const naturalHair = pick(HAIR_COLOURS);
  const dyedHair = pick(DYED_COLOURS);
  return {
    skin: pick(SKIN_TONES), iris: pick(IRIS_COLOURS), style: pick(HAIR_STYLES),
    naturalHair, // of brows and lashes, also when the hair is dyed
    hair: random() < DYED_SHARE ? dyedHair : naturalHair,
    faceWidth: bell(FACE_WIDTH), faceLength: bell(FACE_LENGTH),
    jaw: bell(JAW_WIDTH), chin: bell(CHIN_DEPTH), cheeks: bell(CHEEKS),
    eyeX: bell(EYE_SPACING), eyeY: bell(EYE_Y), eyeWidth: bell(EYE_WIDTH), eyeLength: bell(EYE_LENGTH),
    lid: bell(EYE_LID), eyeTilt: bell(EYE_TILT),
    noseWidth: bell(NOSE_WIDTH), noseLength: bell(NOSE_LENGTH), noseDepth: bell(NOSE_DEPTH),
    earWidth: bell(EAR_WIDTH), earLength: bell(EAR_LENGTH), earOut: bell(EAR_OUT),
    mouthWidth: bell(MOUTH_WIDTH), mouthY: bell(MOUTH_Y), mouthRise: bell(MOUTH_RISE), lips: bell(LIP_THICKNESS),
    browY: bell(BROW_Y), browArch: bell(BROW_ARCH), browPeak: bell(BROW_PEAK), browTilt: bell(BROW_TILT),
    browThickness: bell(BROW_THICKNESS), browLength: bell(BROW_LENGTH), browStart: bell(BROW_START),
    browUneven: bell(BROW_UNEVEN),
    blinkPhase: random() * BLINK_PERIOD,
  };
}

// --- Surfaces -----------------------------------------------------------------------------

/** The surface of the head: point(u, v, w) of the unit sphere's points, at(x, y, out) seen from the front. */
function headSurface(f) {
  const width = (y) => A * 0.97 * (1 - (y < 0 ? 0.13 * (y / B) ** 2 : 0))
    * (1 + f.jaw * Math.exp(-(((y + 0.62) / 0.24) ** 2)));
  const noseY = -0.02 - f.noseLength; // the tip
  function bumps(x, y) {
    const ax = Math.abs(x);
    return f.noseDepth * gauss(x, y, 0, noseY, 0.1 * f.noseWidth, 0.09)
      + 0.5 * f.noseDepth * gauss(x, y, 0, noseY * 0.2, 0.075 * f.noseWidth, 0.8 * f.noseLength)
      + 0.055 * gauss(ax, y, 0.1 * f.noseWidth, noseY - 0.02, 0.055 * f.noseWidth, 0.055)
      + f.cheeks * gauss(ax, y, 0.5, -0.24, 0.19, 0.12)
      + f.chin * gauss(x, y, 0, -0.88, 0.2, 0.13)
      - 0.03 * gauss(ax, y, f.eyeX, f.eyeY, 0.2, 0.15);
  }
  function point(u, v, w) {
    const y = B * v;
    const x = width(y) * u;
    return vec(x, y, C * w + (w > 0 ? bumps(x, y) * smooth(0, 0.35, w) : 0));
  }
  function at(x, y, out = 0) {
    const u = x / width(y);
    const v = y / B;
    const w = Math.sqrt(Math.max(0, 1 - u * u - v * v));
    return point(u, v, w).add(vec(u, v * 0.6, w).normalize().multiplyScalar(out));
  }
  return { point, at, noseY };
}

/**
 * Closed surface: `place(u, v, w)` says where a point of the unit sphere goes. `focus` (0..1) packs
 * the segments closer together toward the front, where the face is.
 */
function closedSurface([around, down], focus, place) {
  const geometry = new THREE.SphereGeometry(1, around, down);
  const position = geometry.attributes.position;
  for (let i = 0; i < position.count; i++) {
    const v = position.getY(i);
    const flat = Math.hypot(position.getX(i), position.getZ(i));
    let angle = Math.atan2(position.getX(i), position.getZ(i));
    angle -= focus * Math.sin(angle);
    const p = place(flat * Math.sin(angle), v, flat * Math.cos(angle));
    position.setXYZ(i, p.x, p.y, p.z);
  }
  geometry.computeVertexNormals();
  // First and last column are the same points: without this the seam shows as an edge.
  const normal = geometry.attributes.normal;
  for (let row = 0; row <= down; row++) {
    const a = row * (around + 1);
    const b = a + around;
    const n = vec(normal.getX(a) + normal.getX(b), normal.getY(a) + normal.getY(b), normal.getZ(a) + normal.getZ(b)).normalize();
    normal.setXYZ(a, n.x, n.y, n.z);
    normal.setXYZ(b, n.x, n.y, n.z);
  }
  return geometry;
}

/** Tube along `points`, `radius(t)` thick, pressed `flat` onto the head: brows, lips and strands. */
function taper(points, around, radius, flat) {
  const n = points.length;
  const positions = [];
  const indices = [];
  for (let i = 0; i < n; i++) {
    const along = points[Math.min(n - 1, i + 1)].clone().sub(points[Math.max(0, i - 1)]).normalize();
    const out = vec(points[i].x * 0.8, 0, 1).normalize();
    const up = out.clone().cross(along).normalize();
    const r = radius(i / (n - 1));
    for (let j = 0; j < around; j++) {
      const angle = (j / around) * 2 * Math.PI;
      const p = points[i].clone().addScaledVector(up, Math.sin(angle) * r).addScaledVector(out, Math.cos(angle) * r * flat);
      positions.push(p.x, p.y, p.z);
      if (i === n - 1) continue;
      const a = i * around + j;
      const b = i * around + ((j + 1) % around);
      indices.push(a, a + around, b, b, a + around, b + around);
    }
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geometry.setIndex(indices);
  geometry.computeVertexNormals();
  return geometry;
}

/** Height of the hairline; `angle`: 0 at the front, PI at the back. */
function hairline(style, angle) {
  const bob = style === 'bob';
  const toSide = smooth(0.95, 1.3, angle);
  const toBack = smooth(1.7, 2.2, angle);
  return (0.62 * (1 - toSide) + (bob ? -0.75 : -0.02) * toSide) * (1 - toBack) + (bob ? -0.85 : -0.6) * toBack;
}

/** A shell that rises out of the scalp above the hairline. */
function hairSurface(style, surface, detail) {
  const thickness = { bob: 0.13, curly: 0.1 }[style] || 0.085;
  return closedSurface(detail.hair, 0, (u, v, w) => {
    const y = B * v;
    const line = hairline(style, Math.atan2(Math.abs(u), w));
    const rise = smooth(line - 0.035, line + 0.05, y);
    let k = 0.95 + (0.05 + thickness) * rise;
    if (style === 'curly') {
      k += rise * 0.07 * Math.sin(u * 17) * Math.sin(v * 17 + 1) * Math.sin(w * 17 + 2);
    } else {
      k += rise * (0.006 * Math.sin(Math.atan2(u, w) * 26) + 0.022 * smooth(0.8, 1, y) * Math.sin(u * 9 + 1) * Math.sin(w * 11));
    }
    return vec(u * A * k, v * B * k, w * C * k);
  });
}

// --- Merging ------------------------------------------------------------------------------

/** Collects geometries into one with vertex colours. */
function createMerger() {
  const positions = [];
  const normals = [];
  const colours = [];
  const indices = [];
  return {
    /** `colour`: a THREE.Color, or colour(x, y, z) per vertex. `matrix` is optional. Disposes the geometry. */
    add(geometry, colour, matrix) {
      if (matrix) geometry.applyMatrix4(matrix);
      const position = geometry.attributes.position;
      const normal = geometry.attributes.normal;
      const offset = positions.length / 3;
      for (let i = 0; i < position.count; i++) {
        const x = position.getX(i); const y = position.getY(i); const z = position.getZ(i);
        const c = typeof colour === 'function' ? colour(x, y, z) : colour;
        positions.push(x, y, z);
        normals.push(normal.getX(i), normal.getY(i), normal.getZ(i));
        colours.push(c.r, c.g, c.b);
      }
      const index = geometry.index.array;
      for (let i = 0; i < index.length; i++) indices.push(index[i] + offset);
      geometry.dispose();
    },
    build() {
      const merged = new THREE.BufferGeometry();
      merged.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
      merged.setAttribute('normal', new THREE.Float32BufferAttribute(normals, 3));
      merged.setAttribute('color', new THREE.Float32BufferAttribute(colours, 3));
      merged.setIndex(indices);
      return merged;
    },
  };
}

// --- Parts --------------------------------------------------------------------------------

function addSkin(merger, f, surface, detail) {
  const base = new THREE.Color(f.skin);
  // Much weaker on darker skin, where the same share of red stands out far more.
  const lightness = base.getHSL({}, THREE.SRGBColorSpace).l;
  const blush = mix(base, '#e0503c', 0.36 * smooth(0.15, 0.85, lightness));
  const colour = new THREE.Color();
  merger.add(closedSurface(detail.head, 0.55, surface.point), (x, y, z) => {
    if (z <= 0) return base;
    const share = 0.95 * gauss(Math.abs(x), y, 0.52, -0.27, 0.25, 0.17) + 0.6 * gauss(x, y, 0, surface.noseY + 0.01, 0.16, 0.1);
    return colour.copy(base).lerp(blush, Math.min(1, share));
  });
}

function addEars(merger, f, detail) {
  const skin = new THREE.Color(f.skin);
  const inner = mix(f.skin, '#a03a28', 0.3);
  for (const side of [1, -1]) {
    const turn = new THREE.Quaternion().setFromAxisAngle(Z_AXIS, -side * f.earOut);
    merger.add(new THREE.SphereGeometry(1, ...detail.ball), skin, new THREE.Matrix4().compose(
      vec(side, -0.04, -0.02), turn, vec(0.1, f.earLength, f.earWidth)));
    if (!detail.details) continue;
    merger.add(new THREE.SphereGeometry(1, ...detail.ball), inner, new THREE.Matrix4().compose(
      vec(side * 1.025, -0.04, 0.65 * f.earWidth), turn, vec(0.055, 0.6 * f.earLength, 0.05)));
  }
}

/** Upper eyelid with its lashes, closed at x rotation 0 and open at -lid. */
function addLid(merger, f, detail, matrix) {
  merger.add(new THREE.SphereGeometry(EYE_RADIUS + 0.014, detail.cap, detail.ball[1], 0, Math.PI * 2, 0, Math.PI / 2),
    new THREE.Color(f.skin), matrix);
  const lashes = new THREE.TorusGeometry(EYE_RADIUS + 0.013, 0.011, detail.around, detail.cap, Math.PI);
  lashes.rotateX(Math.PI / 2);
  merger.add(lashes, mix(f.naturalHair, LASH_SHADE, 0.75), matrix);
}

/** Matrix of an eye: the ball sits in the head, looking straight ahead. */
function eyeMatrix(f, surface, side) {
  const position = surface.at(side * f.eyeX, f.eyeY);
  position.z -= 0.105;
  return new THREE.Matrix4().compose(position,
    new THREE.Quaternion().setFromAxisAngle(Z_AXIS, side * f.eyeTilt), vec(f.eyeWidth, f.eyeLength, 1.05));
}

function addEye(merger, f, detail, matrix) {
  merger.add(new THREE.SphereGeometry(EYE_RADIUS, ...detail.ball), new THREE.Color('#fbf7f0'), matrix);
  const cap = (radius, angle, colour) => {
    const geometry = new THREE.SphereGeometry(radius, detail.cap, detail.details ? 6 : 2, 0, Math.PI * 2, 0, angle);
    merger.add(geometry.rotateX(Math.PI / 2), colour, matrix);
  };
  const iris = new THREE.Color(f.iris);
  // Coarse balls are flatter between their corners: the caps need more distance there.
  const step = detail.details ? 0.001 : 0.004;
  if (detail.details) cap(EYE_RADIUS + step, 0.6, iris.clone().multiplyScalar(0.45));
  cap(EYE_RADIUS + 2 * step, 0.54, iris);
  cap(EYE_RADIUS + 3 * step, 0.27, new THREE.Color('#120c0a'));
  if (detail.details) {
    for (const [x, y, radius] of [[-0.036, 0.036, 0.024], [0.036, -0.03, 0.01]]) {
      const out = vec(x, y, EYE_RADIUS).normalize();
      const geometry = new THREE.CircleGeometry(radius, 12);
      geometry.applyQuaternion(new THREE.Quaternion().setFromUnitVectors(Z_AXIS, out));
      geometry.translate(...out.multiplyScalar(EYE_RADIUS + 0.0055).toArray());
      merger.add(geometry, new THREE.Color(1.5, 1.5, 1.5), matrix); // a reflection, also in the shade
    }
  }
  const lower = new THREE.SphereGeometry(EYE_RADIUS + 0.012, detail.cap, detail.ball[1], 0, Math.PI * 2, Math.PI / 2, Math.PI / 2);
  merger.add(lower.rotateX(f.lid + 0.07), new THREE.Color(f.skin), matrix);
}

function addBrows(merger, f, surface, detail) {
  const colour = mix(f.naturalHair, BROW_SHADE, 0.3);
  const peak = Math.log(0.5) / Math.log(f.browPeak);
  for (const side of [1, -1]) {
    const points = list(detail.along, (t) => surface.at(
      side * (f.browStart + f.browLength * t),
      f.browY + side * f.browUneven + f.browArch * Math.sin(Math.PI * t ** peak) + f.browTilt * t, 0.012));
    merger.add(taper(points, detail.around,
      (t) => f.browThickness * Math.sin(Math.PI * (0.06 + 0.91 * t)) ** 0.6 * (1 - 0.35 * t), 0.55), colour);
  }
}

function addMouth(merger, f, surface, detail) {
  const colour = mix(f.skin, LIP_COLOUR, 0.42);
  const lens = (t) => Math.max(0, Math.sin(Math.PI * t)) ** 0.7;
  const line = (offset, share, out) => list(detail.along + 4, (t) => {
    const a = t * 2 - 1;
    const y = f.mouthY + f.mouthRise * Math.abs(a * share) ** 2.1;
    const p = surface.at(a * f.mouthWidth * share, y + offset * (1 - a * a), 0.006);
    p.z += out;
    return p;
  });
  const lip = (offset, thickness, flat) => merger.add(
    taper(line(offset * f.lips, 0.92, 0), detail.around, (t) => 0.004 + thickness * f.lips * lens(t), flat), colour);
  lip(-0.034, 0.034, 0.75);
  lip(0.02, 0.023, 0.7);
  merger.add(taper(line(0, 1, 0.019), detail.around, (t) => 0.006 + 0.006 * lens(t), 1),
    new THREE.Color(f.skin).multiplyScalar(0.28).lerp(new THREE.Color(LIP_LINE), 0.4));
}

function addHair(merger, f, surface, detail) {
  const colour = new THREE.Color(f.hair);
  merger.add(hairSurface(f.style, surface, detail), colour);
  if (f.style !== 'bun') return;
  merger.add(new THREE.SphereGeometry(0.27, ...detail.ball), colour, new THREE.Matrix4().makeTranslation(0, 1.2, -0.25));
  if (!detail.details) return;
  // Loose strands at the temples.
  for (const [from, to, end] of [[0.76, 0.8, -0.12], [-0.76, -0.79, -0.02], [-0.7, -0.73, 0.2]]) {
    const points = list(12, (t) => surface.at(
      from + (to - from) * t + Math.sign(from) * 0.035 * Math.sin(t * 4), 0.5 + (end - 0.5) * t, 0.022));
    merger.add(taper(points, detail.around, (t) => 0.019 * (1 - t * 0.8), 0.7), colour);
  }
}

/** The whole head but the headband; without the upper eyelids if they are to move. */
function headGeometry(f, detail, withLids) {
  const surface = headSurface(f);
  const merger = createMerger();
  addSkin(merger, f, surface, detail);
  addEars(merger, f, detail);
  for (const side of [1, -1]) {
    const matrix = eyeMatrix(f, surface, side);
    addEye(merger, f, detail, matrix);
    if (withLids) addLid(merger, f, detail, matrix.clone().multiply(new THREE.Matrix4().makeRotationAxis(X_AXIS, -f.lid)));
  }
  addBrows(merger, f, surface, detail);
  addMouth(merger, f, surface, detail);
  addHair(merger, f, surface, detail);
  return merger.build();
}

const bandGeometries = new Map(); // shared by all heads

/** Headband that fits around a hair style. */
function bandGeometry(style) {
  const k = { curly: 1.15, bob: 1.165 }[style] || 1.125;
  let geometry = bandGeometries.get(k);
  if (!geometry) {
    const radius = (y) => Math.sqrt(1 - (y / (B * k)) ** 2) * k;
    geometry = new THREE.LatheGeometry(list(10, (t) => {
      const y = BAND_BOTTOM + (BAND_TOP - BAND_BOTTOM) * t;
      const edge = smooth(0, 0.07, t) * (1 - smooth(0.93, 1, t));
      return new THREE.Vector2(radius(BAND_BOTTOM) * 0.35 + radius(y) * 0.65 + 0.03 * edge - 0.012 * (1 - edge), y);
    }), 40).scale(A, 1, C);
    bandGeometries.set(k, geometry);
  }
  return geometry;
}

// --- Materials ----------------------------------------------------------------------------

/**
 * Lambert with the colours of the vertices, plus some warm light of its own: under the sun from above
 * and the green light from the grass alone, faces look grim.
 */
function headMaterial(options) {
  const material = new THREE.MeshLambertMaterial({ vertexColors: true, ...options });
  material.onBeforeCompile = (shader) => {
    shader.fragmentShader = shader.fragmentShader.replace('#include <emissivemap_fragment>',
      '#include <emissivemap_fragment>\n  totalEmissiveRadiance += diffuseColor.rgb * vec3(0.36, 0.31, 0.28);');
  };
  return material;
}

const solidMaterial = headMaterial({});
let ghostMaterial = null;

// --- Head ---------------------------------------------------------------------------------

/**
 * Head of one figure, looking toward +Z, around the origin: { group, band, skin, setPlayer(seed),
 * setGhost(ghost), blink(seconds), dispose() }. The headband's material is up to the caller.
 */
export function createHead(ghostOpacity) {
  if (!ghostMaterial) {
    // It writes depth, or eyeballs and the inside of the hair would shine through the face.
    ghostMaterial = headMaterial({ transparent: true, opacity: ghostOpacity });
  }
  const group = new THREE.Group();
  const levels = new THREE.LOD(); // the renderer calls its update()
  const coarse = new THREE.Mesh(new THREE.BufferGeometry(), solidMaterial);
  const band = new THREE.Mesh(new THREE.BufferGeometry(), solidMaterial);
  let fine = null; // built when the head is first large in the picture
  let lids = [];
  let features = null;
  let ghost = false;
  levels.add(coarse);
  group.add(levels, band);

  function applyGhost(mesh) {
    mesh.material = ghost ? ghostMaterial : solidMaterial;
    mesh.castShadow = !ghost;
  }

  function dropFine() {
    if (!fine) return;
    levels.remove(fine);
    fine.geometry.dispose();
    lids[0].geometry.dispose(); // both share it
    fine = null;
    lids = [];
  }

  function buildFine() {
    fine = new THREE.Mesh(headGeometry(features, FINE, false), solidMaterial);
    const surface = headSurface(features);
    const merger = createMerger();
    addLid(merger, features, FINE);
    const geometry = merger.build();
    lids = [1, -1].map((side) => {
      const eye = new THREE.Group();
      eyeMatrix(features, surface, side).decompose(eye.position, eye.quaternion, eye.scale);
      const lid = new THREE.Mesh(geometry, solidMaterial);
      lid.rotation.x = -features.lid;
      eye.add(lid);
      fine.add(eye);
      return lid;
    });
    levels.add(fine);
    fine.traverse((part) => { if (part.isMesh) applyGhost(part); });
    fine.updateWorldMatrix(false, true); // the renderer has already updated the others
  }

  // By the size in the picture, not the distance alone: the replay's camera looks from far away
  // through a long lens.
  const eyePosition = new THREE.Vector3();
  const position = new THREE.Vector3();
  levels.update = (camera) => {
    if (!features) return;
    eyePosition.setFromMatrixPosition(camera.matrixWorld);
    position.setFromMatrixPosition(levels.matrixWorld);
    const size = camera.projectionMatrix.elements[5] / Math.max(0.01, eyePosition.distanceTo(position));
    const wasFine = !!fine && fine.visible;
    const isFine = size > (wasFine ? COARSE_BELOW : FINE_FROM);
    if (isFine && !fine) buildFine();
    if (fine) fine.visible = isFine;
    coarse.visible = !isFine;
  };

  return {
    group, band,
    get skin() { return features.skin; },
    setPlayer(seed) {
      dropFine();
      features = drawFeatures(seed);
      coarse.geometry.dispose();
      coarse.geometry = headGeometry(features, COARSE, true);
      band.geometry = bandGeometry(features.style);
      group.scale.set(HEAD_SCALE * features.faceWidth, HEAD_SCALE * features.faceLength, HEAD_SCALE);
    },
    setGhost(on) {
      ghost = on;
      if (on) for (const lid of lids) lid.rotation.x = -features.lid;
      applyGhost(coarse);
      if (fine) fine.traverse((part) => { if (part.isMesh) applyGhost(part); });
    },
    blink(seconds) {
      // Through the lid of a ghost the eyeball shines: closing it would look like staring.
      if (!fine || !fine.visible || ghost) return;
      const phase = (seconds + features.blinkPhase) % BLINK_PERIOD;
      const closed = Math.max(0, 1 - Math.abs(phase - (BLINK_PERIOD - 2 * BLINK_TIME)) / BLINK_TIME);
      for (const lid of lids) lid.rotation.x = -features.lid + (features.lid + 0.5) * closed;
    },
    dispose() {
      dropFine();
      coarse.geometry.dispose();
    },
  };
}
