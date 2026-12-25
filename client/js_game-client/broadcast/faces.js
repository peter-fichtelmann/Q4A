// Faces of the player figures: eyes, nose, ears and mouth, drawn from random distributions that
// are seeded with the hash of the room's and the player's id. Every client and every 3D view therefore shows the
// same face for a player without anything being sent.
// A face is one merged geometry with vertex colours: a single draw call per figure.
import * as THREE from './three.js';

// --- Distributions ------------------------------------------------------------------------
// [mean, spread]: bell-shaped, never further than `spread` from the mean. Metres on a head of
// 0.15 m radius, angles in rad. The headband covers everything above the middle of the head.
const EYE_YAW = [0.37, 0.07];          // half the distance between the eyes, as an angle
const EYE_PITCH = [-0.17, 0.05];       // below the middle of the head
const EYE_WIDTH = [0.025, 0.005];      // half axes
const EYE_HEIGHT = [0.016, 0.005];
const EYE_SLANT = [0.06, 0.2];         // outer corners up
const IRIS_SIZE = [0.0115, 0.0015];
const GAZE_IN = 0.035;                 // irises toward the nose, or the eyes look apart
const NOSE_WIDTH = [0.021, 0.008];     // half of it, at the nostrils
const NOSE_LENGTH = [0.052, 0.013];
const NOSE_DEPTH = [0.03, 0.013];      // how far the tip sticks out
const EAR_HEIGHT = [0.036, 0.01];      // half axes
const EAR_WIDTH = [0.023, 0.006];
const EAR_ANGLE = [0.6, 0.3];          // away from the head
const MOUTH_YAW = [0.33, 0.12];        // half the width, as an angle
const MOUTH_PITCH = [-0.66, 0.05];
const MOUTH_CURVE = [0.05, 0.11];      // corners up (smile) or down, as an angle
const LIP_THICKNESS = [0.0075, 0.003];
const LIP_RED = [0.45, 0.2];           // share of LIP_COLOUR in the skin colour
// [colour, weight]
const IRIS_COLOURS = [
  ['#4a2c17', 45], ['#7a4e24', 20], ['#8a7a3a', 10], ['#4f7a4a', 9], ['#4a7fb0', 11], ['#7d8a94', 5],
];
// ------------------------------------------------------------------------------------------

const LIP_COLOUR = '#a02c34';
const EYE_WHITE = '#f4f1ea';
const PUPIL = '#0c0a09';
const UP = new THREE.Vector3(0, 1, 0);
const FORWARD = new THREE.Vector3(0, 0, 1);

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

function bell(random, [mean, spread]) {
  return mean + spread * ((random() + random() + random()) / 1.5 - 1);
}

function weighted(random, options) {
  let left = random() * options.reduce((sum, option) => sum + option[1], 0);
  for (const [value, weight] of options) {
    left -= weight;
    if (left < 0) return value;
  }
  return options[0][0];
}

/** Everything that tells one face from another. */
function drawFeatures(seed) {
  const random = randomFrom(seed);
  const draw = (distribution) => bell(random, distribution);
  return {
    eyeYaw: draw(EYE_YAW), eyePitch: draw(EYE_PITCH), eyeWidth: draw(EYE_WIDTH), eyeHeight: draw(EYE_HEIGHT),
    eyeSlant: draw(EYE_SLANT), irisSize: draw(IRIS_SIZE), irisColour: weighted(random, IRIS_COLOURS),
    noseWidth: draw(NOSE_WIDTH), noseLength: draw(NOSE_LENGTH), noseDepth: draw(NOSE_DEPTH),
    earHeight: draw(EAR_HEIGHT), earWidth: draw(EAR_WIDTH), earAngle: draw(EAR_ANGLE),
    mouthYaw: draw(MOUTH_YAW), mouthPitch: draw(MOUTH_PITCH), mouthCurve: draw(MOUTH_CURVE),
    lipThickness: draw(LIP_THICKNESS), lipRed: draw(LIP_RED),
  };
}

/** Point at `radius` from the middle of the head; yaw toward +X, pitch up, 0/0 is straight ahead (+Z). */
function onHead(yaw, pitch, radius) {
  return new THREE.Vector3(
    radius * Math.sin(yaw) * Math.cos(pitch), radius * Math.sin(pitch), radius * Math.cos(yaw) * Math.cos(pitch),
  );
}

/** Pyramid with the corners `top`, `tip` and the nostrils `halfWidth` to both sides of `base`. */
function noseGeometry(top, tip, base, halfWidth) {
  const left = base.clone().setX(halfWidth);
  const right = base.clone().setX(-halfWidth);
  const corners = [top, tip, left, top, right, tip, left, tip, right];
  const geometry = new THREE.BufferGeometry().setFromPoints(corners);
  geometry.setIndex(corners.map((_, i) => i));
  geometry.computeVertexNormals();
  return geometry;
}

/** One geometry of all `parts` ({ geometry, colour }), which are disposed. */
function merge(parts) {
  const positions = [];
  const normals = [];
  const colours = [];
  const indices = [];
  for (const { geometry, colour } of parts) {
    const offset = positions.length / 3;
    const count = geometry.attributes.position.count;
    for (const value of geometry.attributes.position.array) positions.push(value);
    for (const value of geometry.attributes.normal.array) normals.push(value);
    for (let i = 0; i < count; i++) colours.push(colour.r, colour.g, colour.b);
    for (const index of geometry.index.array) indices.push(index + offset);
    geometry.dispose();
  }
  const merged = new THREE.BufferGeometry();
  merged.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  merged.setAttribute('normal', new THREE.Float32BufferAttribute(normals, 3));
  merged.setAttribute('color', new THREE.Float32BufferAttribute(colours, 3));
  merged.setIndex(indices);
  return merged;
}

/**
 * Face for a head of `headRadius` around the origin that looks toward +Z. The caller disposes it.
 * `seed`: hash of the room's and the player's id; `skinColour`: CSS colour of the head.
 */
export function createFaceGeometry(seed, skinColour, headRadius) {
  const f = drawFeatures(seed);
  const skin = new THREE.Color(skinColour);
  const parts = [];

  /** Ellipsoid with half axes sx, sy, sz, turned by `turn` and moved to `at`. */
  function blob(sx, sy, sz, turn, at, colour) {
    const geometry = new THREE.SphereGeometry(1, 12, 8);
    geometry.applyMatrix4(new THREE.Matrix4().compose(at, turn, new THREE.Vector3(sx, sy, sz)));
    parts.push({ geometry, colour });
  }

  const white = new THREE.Color(EYE_WHITE);
  const iris = new THREE.Color(f.irisColour);
  const pupil = new THREE.Color(PUPIL);
  // The iris never reaches over the lids of a narrow eye.
  const irisHeight = Math.min(f.irisSize, f.eyeHeight * 0.92);
  for (const side of [1, -1]) {
    const out = onHead(side * f.eyeYaw, f.eyePitch, 1);
    const turn = new THREE.Quaternion().setFromUnitVectors(FORWARD, out);
    const slanted = turn.clone().multiply(new THREE.Quaternion().setFromAxisAngle(FORWARD, side * f.eyeSlant));
    blob(f.eyeWidth, f.eyeHeight, 0.007, slanted, out.clone().multiplyScalar(headRadius - 0.001), white);
    const gaze = onHead(side * (f.eyeYaw - GAZE_IN), f.eyePitch, 1);
    blob(f.irisSize, irisHeight, 0.004, turn, gaze.clone().multiplyScalar(headRadius + 0.0035), iris);
    blob(f.irisSize * 0.5, Math.min(f.irisSize * 0.5, irisHeight), 0.003, turn,
      gaze.clone().multiplyScalar(headRadius + 0.006), pupil);

    const earTurn = new THREE.Quaternion().setFromAxisAngle(UP, -side * f.earAngle);
    blob(0.009, f.earHeight, f.earWidth, earTurn,
      new THREE.Vector3(side * (headRadius + 0.006), -0.022, -f.earWidth * 0.4), skin);
  }

  // Nose: a ridge from between the eyes down to a round tip. A little darker than the skin, or it
  // would vanish in the flat light when seen from the front.
  const noseColour = skin.clone().multiplyScalar(0.88);
  const top = onHead(0, f.eyePitch + 0.06, headRadius - 0.004);
  const basePitch = Math.asin(Math.max(-0.9, (top.y - f.noseLength) / headRadius));
  const base = onHead(0, basePitch, headRadius - 0.004);
  const tip = base.clone();
  tip.z += f.noseDepth;
  parts.push({ geometry: noseGeometry(top, tip, base, f.noseWidth), colour: noseColour });
  const round = f.noseWidth * 0.45;
  blob(round, round, round, new THREE.Quaternion(), tip.clone().lerp(top, 0.08).setZ(tip.z - round * 0.7), noseColour);

  // Mouth: a tube along the head whose ends sink into it, which makes the corners pointed.
  const points = [];
  for (let i = -3; i <= 3; i++) {
    const t = i / 3;
    points.push(onHead(t * f.mouthYaw, f.mouthPitch + f.mouthCurve * t * t,
      headRadius - 0.001 - (f.lipThickness + 0.001) * t * t));
  }
  parts.push({
    geometry: new THREE.TubeGeometry(new THREE.CatmullRomCurve3(points), 12, f.lipThickness, 6),
    colour: skin.clone().lerp(new THREE.Color(LIP_COLOUR), f.lipRed),
  });
  return merge(parts);
}
