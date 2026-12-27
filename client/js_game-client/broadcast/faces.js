// Looks of the player figures: body height, and the head with face, hair and headband. Everything that tells one from another is
// drawn from random distributions that are seeded with the hash of the room's and the player's id,
// so every client and every 3D view shows the same head. Only what players set themselves in the
// popup of the game room is sent (State.looks).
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
// These are also the sliders of the appearance popup in the game room (appearance_editor.js, which
// has their labels), from mean - spread to mean + spread.
export const FEATURES = {
  head: {
    faceWidth: [1, 0.06],         // of the whole head, relative
    faceLength: [1, 0.05],
    jaw: [0.05, 0.05],
    chin: [0.075, 0.035],
    cheeks: [0.045, 0.02],
  },
  eyes: {
    eyeX: [0.37, 0.025],          // from the middle of the face
    eyeY: [0.02, 0.02],
    eyeWidth: [1.05, 0.09],       // relative
    eyeLength: [1.05, 0.07],
    lid: [0.5, 0.07],             // rad the upper lid is open
    eyeTilt: [0.02, 0.07],        // outer corners up
  },
  brows: {
    browStart: [0.185, 0.025],    // from the middle of the face
    browY: [0.263, 0.01],
    browLength: [0.35, 0.035],
    browThickness: [0.036, 0.01],
    browArch: [0.022, 0.014],
    browPeak: [0.59, 0.08],       // where along the brow it is highest
    browTilt: [0, 0.014],
    browUneven: [0, 0.005],
  },
  nose: {
    noseWidth: [1, 0.28],         // relative
    noseLength: [0.21, 0.05],     // from the bridge to the tip
    noseDepth: [0.15, 0.035],
  },
  ears: {
    earWidth: [0.13, 0.03],
    earLength: [0.2, 0.045],
    earOut: [0.12, 0.1],          // rad away from the head at the top
  },
  mouth: {
    mouthWidth: [0.3, 0.05],      // half of it
    mouthY: [-0.56, 0.03],
    mouthRise: [0.045, 0.022],    // the corners: from almost neutral to a slight smile
    lips: [1, 0.35],              // thickness, relative
  },
  beard: {
    beardLength: [0.075, 0.035],  // away from the skin; not of stubble
  },
  glasses: {
    glassesWidth: [0.26, 0.025],  // half of a lens
    glassesHeight: [0.215, 0.03],
  },
};

/** Body height (cm): normal distribution, cut off `range` from the mean (3 standard deviations). */
export const HEIGHT = { mean: 170, deviation: 10, range: 30 };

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
const HAIR_STYLES = [
  ['short', 4], ['curly', 3], ['bob', 2], ['bun', 2], ['bald', 1], ['buzz', 2], ['pixie', 2],
  ['ponytail', 3], ['braid', 2], ['pigtails', 2],
];
const BEARD_SHARE = 1 / 6; // of the players: 2 of 12 on average
const BEARDS = [['full', 3], ['goatee', 2], ['moustache', 2], ['stubble', 3]];
const GLASSES_SHARE = 1 / 6; // of the players: 2 of 12 on average
const GLASSES = [['round', 1], ['square', 1]];
const FRAME_COLOURS = [
  ['#26242a', 3], ['#5b3a22', 3], ['#9a7b45', 2], ['#8f969c', 2], ['#a3262e', 1], ['#27508f', 1],
];
// ------------------------------------------------------------------------------------------

// Half axes of the head.
const A = 0.98;
const B = 1.12;
const C = 0.95;
const EYE_RADIUS = 0.2;
// How thick the hair is, and `band`: the size of the headband around it (1 is the bare head).
const HAIR = {
  short: { thickness: 0.085, band: 1.125 },
  curly: { thickness: 0.1, band: 1.15 },
  bob: { thickness: 0.13, band: 1.165 },
  bun: { thickness: 0.085, band: 1.125 },
  bald: { thickness: 0, band: 1.045 },
  buzz: { thickness: 0.03, band: 1.075 },
  pixie: { thickness: 0.03, band: 1.085 }, // the sides; see hairSurface() for the top
  ponytail: { thickness: 0.075, band: 1.115 },
  braid: { thickness: 0.075, band: 1.115 },
  pigtails: { thickness: 0.075, band: 1.115 },
};
const HAIR_TIE = '#33323a';
const BAND_BOTTOM = 0.47;
const BAND_TOP = 0.93;
const BROW_SHADE = '#2a1609';
const LASH_SHADE = '#1c100a';
const LIP_COLOUR = '#b8483f';
const LIP_LINE = '#5a1a16';

// Segments: [around, top to bottom] of the closed surfaces, and of the small parts.
const FINE = { head: [72, 56], hair: [96, 64], beard: [110, 90], strand: [10, 8], ball: [20, 14], cap: 20, along: 20, around: 8, details: true };
const COARSE = { head: [30, 24], hair: [28, 20], beard: [64, 60], strand: [5, 4], ball: [8, 6], cap: 8, along: 7, around: 4, details: false };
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

/** What can be chosen for the parts of a look that are no sliders. `brows` are also the lashes. */
export const CHOICES = {
  skin: SKIN_TONES.map(([value]) => value),
  style: HAIR_STYLES.map(([value]) => value),
  hair: [...HAIR_COLOURS, ...DYED_COLOURS].map(([value]) => value),
  brows: HAIR_COLOURS.map(([value]) => value),
  iris: IRIS_COLOURS.map(([value]) => value),
  beard: ['shaven', ...BEARDS.map(([value]) => value)],
  beardColour: HAIR_COLOURS.map(([value]) => value),
  glasses: ['none', ...GLASSES.map(([value]) => value)],
  frame: FRAME_COLOURS.map(([value]) => value),
};

/**
 * Seed of the random look of a player in a room (32 bit FNV-1a, then mixed: ids that differ in one
 * character share nothing). `key`: the player's id, or the slot of a computer player. With the room,
 * as seekers and the flag runner have the same ids in every match.
 */
export function lookSeed(roomId, key) {
  const text = `${roomId}:${key}`;
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  h = Math.imul(h ^ (h >>> 16), 0x85ebca6b);
  h = Math.imul(h ^ (h >>> 13), 0xc2b2ae35);
  return (h ^ (h >>> 16)) >>> 0;
}

/**
 * The look of a player: one of CHOICES each, and where in its range every feature is, from -1 to 1.
 * Drawn at random from `seed`; valid parts of `appearance` (what was set in the game room) replace that.
 */
export function createLook(seed, appearance = null) {
  const random = randomFrom(seed);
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
  const look = {
    skin: pick(SKIN_TONES), iris: pick(IRIS_COLOURS), style: pick(HAIR_STYLES),
    hair: random() < DYED_SHARE ? dyedHair : naturalHair,
    brows: naturalHair, // also when the hair is dyed
  };
  for (const group of Object.values(FEATURES)) {
    for (const name of Object.keys(group)) {
      look[name] = (random() + random() + random()) / 1.5 - 1;
      const value = appearance && appearance[name];
      if (typeof value === 'number' && Math.abs(value) <= 1) look[name] = value;
    }
  }
  const beard = pick(BEARDS);
  look.beard = random() < BEARD_SHARE ? beard : 'shaven';
  look.beardColour = naturalHair;
  const shape = pick(GLASSES);
  look.glasses = random() < GLASSES_SHARE ? shape : 'none';
  look.frame = pick(FRAME_COLOURS);
  const normal = Math.sqrt(-2 * Math.log(1 - random())) * Math.cos(2 * Math.PI * random()); // Box-Muller
  look.height = Math.min(1, Math.max(-1, normal * HEIGHT.deviation / HEIGHT.range));
  const height = appearance && appearance.height;
  if (typeof height === 'number' && Math.abs(height) <= 1) look.height = height;
  for (const [name, options] of Object.entries(CHOICES)) {
    if (appearance && options.includes(appearance[name])) look[name] = appearance[name];
  }
  return look;
}

/** Body height of a look in cm. */
export function heightOf(look) {
  return HEIGHT.mean + HEIGHT.range * look.height;
}

/** A look with its features in head units and rad. */
function measure(look) {
  const f = { ...look };
  for (const group of Object.values(FEATURES)) {
    for (const [name, [mean, spread]] of Object.entries(group)) f[name] = mean + spread * look[name];
  }
  return f;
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

/**
 * Tube along `points`, `radius(t)` thick, pressed `flat` onto the head: brows, lips and strands.
 * `outward`: the direction it is pressed in, by default away from the face.
 */
function taper(points, around, radius, flat, outward = null) {
  const n = points.length;
  const positions = [];
  const indices = [];
  for (let i = 0; i < n; i++) {
    const along = points[Math.min(n - 1, i + 1)].clone().sub(points[Math.max(0, i - 1)]).normalize();
    const out = outward || vec(points[i].x * 0.8, 0, 1).normalize();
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

/** Half the width of the parting between two pigtails. */
const PARTING = 0.035;

/** A shell that rises out of the scalp above the hairline. */
function hairSurface(style, detail) {
  const { thickness } = HAIR[style];
  const cropped = style === 'buzz' || style === 'pixie';
  return closedSurface(detail.hair, 0, (u, v, w) => {
    const y = B * v;
    const line = hairline(style, Math.atan2(Math.abs(u), w));
    const rise = smooth(line - 0.035, line + 0.05, y);
    let k = 0.95 + (0.05 + thickness) * rise;
    if (style === 'curly') {
      k += rise * 0.07 * Math.sin(u * 17) * Math.sin(v * 17 + 1) * Math.sin(w * 17 + 2);
    } else if (!cropped) {
      k += rise * (0.006 * Math.sin(Math.atan2(u, w) * 26) + 0.022 * smooth(0.8, 1, y) * Math.sin(u * 9 + 1) * Math.sin(w * 11));
    }
    if (style === 'pigtails') k -= 0.05 * rise * (1 - smooth(0, 2 * PARTING, Math.abs(u)));
    if (style === 'pixie') {
      // Long on top, in locks combed to one side and forward.
      const top = smooth(0.8, 0.98, y);
      k += top * (0.11 + 0.05 * w + 0.03 * Math.sin(u * 7 - w * 13) + 0.012 * Math.sin(u * 19 - w * 31));
    }
    return vec(u * A * k, v * B * k, w * C * k);
  });
}

/**
 * How much of a beard there is at a point of the head, 0..1. A full beard goes from ear to ear and
 * under the chin; the lips are always free.
 */
function beardMask(f, x, y, z) {
  const ax = Math.abs(x);
  const top = f.mouthY + 0.22; // of the moustache, under the nose
  const edge = (line) => smooth(line + 0.03, line - 0.03, y);
  const lips = Math.hypot(x / (f.mouthWidth + 0.03), (y - f.mouthY - 0.01) / (0.075 * f.lips + 0.03));
  let share;
  if (f.beard === 'moustache') {
    // Thinner toward the ends, which hang down a little beside the mouth.
    const low = f.mouthY + 0.04 - 0.7 * ax * ax;
    share = edge(top - 1.5 * ax * ax) * smooth(low - 0.03, low + 0.03, y) * smooth(f.mouthWidth + 0.1, f.mouthWidth - 0.02, ax);
  } else if (f.beard === 'goatee') {
    // Round the mouth, narrower toward the chin.
    const half = f.mouthWidth + 0.09 - 0.2 * smooth(f.mouthY - 0.05, -1.1, y);
    share = edge(top - 1.1 * ax * ax) * smooth(half + 0.03, half - 0.05, ax);
  } else {
    const cheek = top - 0.13 * smooth(0.15, 0.4, ax) + 0.42 * smooth(0.45, 0.85, ax);
    share = edge(cheek);
  }
  return share * smooth(0.85, 1.12, lips) * smooth(-0.3, 0, z);
}

/** The beard as a shell on the skin; only the part that is there. */
function beardSurface(f, surface, detail) {
  const { beardLength } = f;
  const shown = [];
  const geometry = closedSurface(detail.beard, 0.6, (u, v, w) => {
    const p = surface.point(u, v, w);
    const share = beardMask(f, p.x, p.y, p.z);
    shown.push(share > 0);
    // Longest at the chin, and a little uneven.
    const chin = smooth(-0.7, -1.0, p.y) * smooth(0.5, 0.1, Math.abs(p.x));
    const hairs = 0.012 * Math.sin(p.x * 34) * Math.sin(p.y * 23 + Math.abs(p.x) * 9);
    const thickness = f.beard === 'moustache' ? Math.min(0.07, beardLength) : beardLength;
    const out = -0.03 + share * (0.03 + thickness * (1 + chin) + hairs);
    return p.add(vec(u, v * 0.6, w).normalize().multiplyScalar(out));
  });
  const index = geometry.index.array;
  const kept = [];
  for (let i = 0; i < index.length; i += 3) {
    if (shown[index[i]] || shown[index[i + 1]] || shown[index[i + 2]]) kept.push(index[i], index[i + 1], index[i + 2]);
  }
  geometry.setIndex(kept);
  return geometry;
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
  const stubble = f.beard === 'stubble' ? new THREE.Color(f.beardColour) : null;
  merger.add(closedSurface(detail.head, 0.55, surface.point), (x, y, z) => {
    if (stubble) {
      const share = 0.5 * beardMask(f, x, y, z);
      if (share > 0) return colour.copy(base).lerp(stubble, share);
    }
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
  merger.add(lashes, mix(f.brows, LASH_SHADE, 0.75), matrix);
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
  const colour = mix(f.brows, BROW_SHADE, 0.3);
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

/**
 * Plait along `path` (points), `width(t)` across. `side`: unit vector across the plait, along the
 * head. Ends in a hair tie and a tuft.
 */
function addPlait(merger, path, width, side, colour, detail) {
  const curve = new THREE.CatmullRomCurve3(path);
  const strands = Math.round(curve.getLength() / 0.095);
  const basis = new THREE.Matrix4();
  for (let i = 0; i < strands; i++) {
    const t = i / (strands - 1);
    const w = width(t);
    const along = curve.getTangentAt(t);
    const out = side.clone().cross(along).normalize();
    // Strands come in from the left and the right in turn, slanted toward the middle.
    const hand = i % 2 ? 1 : -1;
    const across = along.clone().cross(out).normalize();
    const turn = new THREE.Quaternion().setFromRotationMatrix(basis.makeBasis(across, along, out));
    turn.multiply(new THREE.Quaternion().setFromAxisAngle(Z_AXIS, hand * 0.65));
    const at = curve.getPointAt(t).addScaledVector(across, hand * 0.4 * w);
    merger.add(new THREE.SphereGeometry(1, ...detail.strand), colour,
      new THREE.Matrix4().compose(at, turn, vec(0.55 * w, 1.05 * w, 0.62 * w)));
  }
  const end = curve.getPointAt(1);
  const down = curve.getTangentAt(1);
  const w = width(1);
  merger.add(new THREE.SphereGeometry(1, ...detail.strand), new THREE.Color(HAIR_TIE),
    new THREE.Matrix4().makeScale(0.62 * w, 0.4 * w, 0.62 * w).setPosition(end.clone().addScaledVector(down, 0.6 * w)));
  merger.add(taper(list(6, (t) => end.clone().addScaledVector(down, w * (0.7 + 2.2 * t))), detail.around,
    (t) => w * (0.35 + 0.9 * t) * (1 - t) ** 0.5 + 0.004, 0.8, side), colour);
}

function addHair(merger, f, surface, detail) {
  if (f.style === 'bald') return;
  const hair = new THREE.Color(f.hair);
  const skin = new THREE.Color(f.skin);
  const shade = new THREE.Color();
  let colour = hair;
  if (f.style === 'buzz' || f.style === 'pixie') {
    // The scalp shines through where the hair is cropped: more at the sides than on top.
    const least = f.style === 'buzz' ? 0.12 : 0;
    colour = (x, y) => shade.copy(hair).lerp(skin, least + (0.38 - least) * smooth(0.85, 0.1, y));
  } else if (f.style === 'pigtails') {
    colour = (x, y, z) => shade.copy(hair).lerp(skin, 0.75 * (1 - smooth(0.4 * PARTING, 1.2 * PARTING, Math.abs(x))));
  }
  merger.add(hairSurface(f.style, detail), colour);

  if (f.style === 'bun') {
    merger.add(new THREE.SphereGeometry(0.27, ...detail.ball), hair, new THREE.Matrix4().makeTranslation(0, 1.2, -0.25));
    if (!detail.details) return;
    // Loose strands at the temples.
    for (const [from, to, end] of [[0.76, 0.8, -0.12], [-0.76, -0.79, -0.02], [-0.7, -0.73, 0.2]]) {
      const points = list(12, (t) => surface.at(
        from + (to - from) * t + Math.sign(from) * 0.035 * Math.sin(t * 4), 0.5 + (end - 0.5) * t, 0.022));
      merger.add(taper(points, detail.around, (t) => 0.019 * (1 - t * 0.8), 0.7), hair);
    }
  } else if (f.style === 'ponytail') {
    // Tied above the headband, falls down behind it.
    const curve = new THREE.CatmullRomCurve3([
      vec(0, 0.98, -0.55), vec(0, 1.17, -0.85), vec(0, 1.08, -1.2), vec(0, 0.62, -1.4), vec(0, 0.05, -1.4), vec(0, -0.55, -1.28),
    ]);
    const thickness = (t) => 0.02 + 0.27 * smooth(-0.35, 0.4, t) * (1 - t ** 2.6);
    merger.add(taper(curve.getPoints(detail.along), 2 * detail.around, thickness, 1.1, X_AXIS), hair);
    merger.add(new THREE.SphereGeometry(1, ...detail.ball), new THREE.Color(HAIR_TIE),
      new THREE.Matrix4().makeRotationX(-0.6).scale(vec(0.17, 0.17, 0.09)).setPosition(0, 1.1, -0.72));
  } else if (f.style === 'braid') {
    // French braid: plaited along the head from the crown, under the headband, then down the back.
    addPlait(merger, [
      vec(0, 1.17, -0.3), vec(0, 0.98, -0.72), vec(0, 0.6, -1.0), vec(0, 0.1, -1.13), vec(0, -0.4, -1.12), vec(0, -0.9, -1.12), vec(0, -1.35, -1.15),
    ], (t) => 0.11 + 0.12 * smooth(0, 0.35, t) - 0.1 * smooth(0.55, 1, t), X_AXIS, hair, detail);
  } else if (f.style === 'pigtails') {
    for (const side of [1, -1]) {
      // From behind the ears over the shoulders to the front.
      addPlait(merger, [
        vec(side * 0.72, 0.4, -0.78), vec(side * 0.97, 0.02, -0.5), vec(side * 1.05, -0.4, -0.3), vec(side * 1.03, -0.85, -0.08), vec(side * 1, -1.28, 0.12),
      ], (t) => 0.17 - 0.06 * smooth(0.4, 1, t), Z_AXIS, hair, detail);
    }
  }
}

function addBeard(merger, f, surface, detail) {
  if (f.beard === 'shaven' || f.beard === 'stubble') return; // stubble: see addSkin()
  merger.add(beardSurface(f, surface, detail), new THREE.Color(f.beardColour));
}

/**
 * Where the glasses sit: the height of their middle, the depth of the lenses, how far a point at x
 * is bent back, and the outline of a lens as `corners` points.
 */
function glassesShape(f, surface) {
  const y = f.eyeY - 0.03;
  const front = surface.at(f.eyeX, f.eyeY).z + 0.17; // clear of the open eyelids
  const bow = (x) => front - 0.35 * Math.max(0, x - f.eyeX) ** 1.5; // the outer edges bend back
  const roundness = f.glasses === 'round' ? 1 : 0.45; // exponent of the outline, 1 is an ellipse
  const bend = (value) => Math.sign(value) * Math.abs(value) ** roundness;
  const outline = (side, corners) => Array.from({ length: corners }, (_, i) => {
    const angle = (i / corners) * 2 * Math.PI;
    const x = f.eyeX + f.glassesWidth * bend(Math.cos(angle));
    return vec(side * x, y + f.glassesHeight * bend(Math.sin(angle)), bow(x));
  });
  return { y, front, bow, outline };
}

/** The frame of the glasses; the lenses are a mesh of their own, see lensGeometry(). */
function addGlasses(merger, f, surface, detail) {
  if (f.glasses === 'none') return;
  const colour = new THREE.Color(f.frame);
  const { y, front, bow, outline } = glassesShape(f, surface);
  const tube = (points, closed, segments, radius) => merger.add(
    new THREE.TubeGeometry(new THREE.CatmullRomCurve3(points, closed), segments, radius, detail.around, closed), colour);
  const corners = detail.details ? 32 : 12;
  for (const side of [1, -1]) {
    tube(outline(side, corners), true, corners * 2, 0.019);
    // Over the ear.
    const outer = f.eyeX + f.glassesWidth;
    tube([
      vec(side * outer, y + 0.08, bow(outer)), vec(side * (outer + 0.09), y + 0.08, bow(outer) - 0.1),
      vec(side * 0.95, 0.07, 0.45), vec(side * 1.06, 0.08, 0), vec(side * 1.04, -0.02, -0.16),
    ], false, detail.along, 0.018);
  }
  const inner = f.eyeX - f.glassesWidth;
  const ridge = Math.max(front, surface.at(0, y + 0.1).z + 0.03);
  tube([vec(inner, y + 0.05, front), vec(0, y + 0.1, ridge), vec(-inner, y + 0.05, front)], false, detail.along, 0.018);
}

/** Both lenses, slightly domed. uv: -1..1 from edge to edge of a lens. */
function lensGeometry(f) {
  const { y, front, outline } = glassesShape(f, headSurface(f));
  const corners = 32;
  const positions = [];
  const uvs = [];
  const indices = [];
  for (const side of [1, -1]) {
    const middle = positions.length / 3;
    positions.push(side * f.eyeX, y, front + 0.02);
    uvs.push(0, 0);
    for (const point of outline(side, corners)) {
      positions.push(point.x, point.y, point.z);
      uvs.push((point.x - side * f.eyeX) / f.glassesWidth, (point.y - y) / f.glassesHeight);
    }
    for (let i = 0; i < corners; i++) {
      const a = middle + 1 + i;
      const b = middle + 1 + ((i + 1) % corners);
      // Mirrored on the other side, so the order turns around there.
      if (side > 0) indices.push(middle, a, b); else indices.push(middle, b, a);
    }
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geometry.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
  geometry.setIndex(indices);
  return geometry;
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
  addBeard(merger, f, surface, detail);
  addHair(merger, f, surface, detail);
  addGlasses(merger, f, surface, detail);
  return merger.build();
}

const bandGeometries = new Map(); // shared by all heads

/** Headband that fits around a hair style. */
function bandGeometry(style) {
  const k = HAIR[style].band;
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

// Clear glass: a faint shine, stronger toward the edge, and two slanted reflections that wander over
// the lens when the head turns. Nowhere so strong that it hides the eye.
const lensMaterial = new THREE.ShaderMaterial({
  transparent: true,
  depthWrite: false,
  vertexShader: `
    varying vec2 vUv;
    varying float vShift;
    void main() {
      vUv = uv;
      vec4 mv = modelViewMatrix * vec4(position, 1.0);
      vec3 view = normalize(-mv.xyz);
      vec3 right = normalize(modelViewMatrix[0].xyz);
      vec3 up = normalize(modelViewMatrix[1].xyz);
      vShift = 1.3 * dot(view, right) + 0.8 * dot(view, up);
      gl_Position = projectionMatrix * mv;
    }`,
  fragmentShader: `
    varying vec2 vUv;
    varying float vShift;
    float streak(float at, float middle, float halfWidth) {
      return 1.0 - smoothstep(halfWidth * 0.6, halfWidth, abs(at - middle));
    }
    void main() {
      float across = 0.8 * vUv.x - 0.6 * vUv.y + vShift;
      float shine = max(streak(across, -0.55, 0.2), 0.7 * streak(across, -0.2, 0.07));
      float edge = smoothstep(0.55, 1.0, max(abs(vUv.x), abs(vUv.y)));
      gl_FragColor = vec4(vec3(0.86, 0.94, 1.0), 0.06 + 0.08 * edge + 0.3 * shine);
      #include <colorspace_fragment>
    }`,
});

const solidMaterial = headMaterial({});
let ghostMaterial = null;

// --- Head ---------------------------------------------------------------------------------

/**
 * Head of one figure, looking toward +Z, around the origin: { group, band, setLook(look),
 * setGhost(ghost), blink(seconds), dispose() }. `look`: see createLook(). The headband's material is up to the caller.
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
  let lenses = null; // of the fine level only; null without glasses
  let features = null;
  let blinkPhase = 0; // s
  let ghost = false;
  levels.add(coarse);
  group.add(levels, band);

  function applyGhost(mesh) {
    mesh.material = ghost ? ghostMaterial : solidMaterial;
    mesh.castShadow = !ghost;
  }

  function ghostFine() {
    if (!fine) return;
    for (const part of [fine, ...lids]) applyGhost(part);
    if (lenses) lenses.visible = !ghost; // the reflections would stand out from the faint head
  }

  function dropFine() {
    if (!fine) return;
    levels.remove(fine);
    fine.geometry.dispose();
    lids[0].geometry.dispose(); // both share it
    if (lenses) lenses.geometry.dispose();
    lenses = null;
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
    if (features.glasses !== 'none') {
      lenses = new THREE.Mesh(lensGeometry(features), lensMaterial);
      fine.add(lenses);
    }
    levels.add(fine);
    ghostFine();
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
    setLook(look) {
      dropFine();
      if (!features) blinkPhase = Math.random() * BLINK_PERIOD;
      features = measure(look);
      coarse.geometry.dispose();
      coarse.geometry = headGeometry(features, COARSE, true);
      band.geometry = bandGeometry(features.style);
      group.scale.set(HEAD_SCALE * features.faceWidth, HEAD_SCALE * features.faceLength, HEAD_SCALE);
    },
    setGhost(on) {
      ghost = on;
      if (on) for (const lid of lids) lid.rotation.x = -features.lid;
      applyGhost(coarse);
      ghostFine();
    },
    blink(seconds) {
      // Through the lid of a ghost the eyeball shines: closing it would look like staring.
      if (!fine || !fine.visible || ghost) return;
      const phase = (seconds + blinkPhase) % BLINK_PERIOD;
      const closed = Math.max(0, 1 - Math.abs(phase - (BLINK_PERIOD - 2 * BLINK_TIME)) / BLINK_TIME);
      for (const lid of lids) lid.rotation.x = -features.lid + (features.lid + 0.5) * closed;
    },
    dispose() {
      dropFine();
      coarse.geometry.dispose();
    },
  };
}
