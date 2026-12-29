// Procedural low-poly player figures for the broadcast view, posed from the 2D state.
// createFigure / updateFigure are the seam where a rigged glTF model can replace them later;
// createPlayers().update pools figures by id and works out who a figure interacts with
// (tackle partner, flag runner and its closest seeker).
// Lunges, jumps and leans move the body inside `root` only: root and the ground rings always
// stay at the true 2D position. Players differ in height: `body` is scaled as a whole, so lengths
// inside it are those of a figure FIGURE_HEIGHT tall. This is for looks only, the game knows no heights.
import * as THREE from './three.js';
import { Config } from '../config.js';
import { State } from '../state.js';
import { createHead, createLook, heightOf, lookSeed } from './faces.js';
import { teamLetter, roleName, isDodgeball, isHeld } from '../palette.js';

const FLAG_RUNNER_ID = '__flag_runner__';

// Body dimensions (metres). Proportions are exaggerated (big head, thick limbs) because a
// figure is only 40-90 px tall on screen.
const HIP_Y = 0.92;
const HIP_X = 0.1;
const THIGH_LEN = 0.44;
const SHIN_LEN = 0.42; // knee to ankle
const SOLE = 0.06; // ankle to sole
const TOE_Z = 0.175;
const HEEL_Z = 0.075;
const SHOULDER_Y = 0.5; // above the hip pivot
const SHOULDER_X = 0.25;
const UPPER_ARM_LEN = 0.29;
const FOREARM_LEN = 0.28; // elbow to hand centre
const HEAD_Y = 0.785; // above the hip pivot
const FIGURE_HEIGHT = 1.87; // m, sole to crown, before it is scaled to the player's height
const BALL_REACH_GAP = 0.13; // hand stops at the ball's surface, not its centre

// The stick between the legs. Held in front with one hand while running; the thighs keep it when
// both hands are needed: for a catch and (nearly) standing still.
const STICK_LENGTH = 1.0; // m, half of it in front of the body and half behind
const STICK_RADIUS = 0.0175; // m, 3.5 cm across
const STICK_Y = -0.125; // below the hip pivot: just under the shorts
const STICK_GRIP = 0.29; // m from its middle to the hand
const STICK_TILT = 0.36; // rad, front end up while held ...
const STICK_REST_TILT = 0.04; // ... and between the thighs only
const STICK_YAW = 0.2; // rad toward the hand that holds it
const ARM_REACH = 0.555; // m, comfortable reach; the stick comes up to a hand that is further away
const RIDE_SPEED = 0.9; // m/s real: from here on a hand goes to the stick ...
const REST_SPEED = 0.5; // ... and below this it lets go
const GRIP_TIME = 0.14; // s for a hand to change between stick, ball and free

// Catching and picking up.
const CATCH_LEAD = 0.35; // s before the ball arrives both hands go for it
const CATCH_MISS = 0.8; // m, balls passing further away are left alone
const CATCH_HOLD = 0.45; // s both hands stay at a ball just caught
const HANDS_APART = 0.15; // m from the ball's centre to each of two hands
// The game lets a ball be held anywhere, also in the middle of the player. It is drawn outside of the body: an
// ellipse around the spine, up to just before the jersey (clear of the shorts) and to the outside of the upper arms.
const BODY_HALF_WIDTH = 0.31; // m
const BODY_HALF_DEPTH = 0.17; // m
const BALL_BODY_GAP = 0.03; // m between body and ball
const BALL_FRONT_PULL = 0.3; // how much a ball near the spine goes to the front rather than to its own side
const BALL_SHIFT_TAU = 0.05; // s

// A beater catching an opponent dodgeball: it flies on against the chest, both hands cover it there, and
// after a moment it is carried like any other ball.
const HUG_MAX_FLIGHT = 0.1; // s from the hands' reach to the chest at most
const HUG_BOUNCE = 0.05; // m it comes off the chest before the hands are there
const HUG_BOUNCE_TIME = 0.18; // s
const HUG_COVER_TIME = 0.2; // s after the hit until both hands press it against the chest
const HUG_SECONDS = 0.8; // from the hit until the hands bring it forward ...
const HUG_RELEASE_TIME = 0.3; // ... which takes this long
const HUG_Y = 0.33; // above the hip pivot, the ball's centre
const CHEST_FRONT = 0.139; // m from the spine to the front of the jersey
const HUG_SQUASH = 0.012; // m the ball sinks into it

// Walking and running. Speeds in m/s real.
const GAIT_TAU = 0.12; // s, smooths the 20 Hz velocity steps that drive the legs
const HEADING_TAU = 0.1; // s, long enough that one flipped tick does not turn the figure
const RUN_FULL_SPEED = 3; // where lean and arm swing reach full amplitude
const STRIDE_RAMP_SPEED = 0.8; // below this the steps shrink to nothing
const MAX_HALF_STRIDE = 0.44; // m, foot travel in front of the hip
const MAX_SIDE_STEP = 0.24; // m, side shuffle
// Above RUN_ON_SPEED the walk turns into a run: each foot is on the grass for less than half of the
// time, so that both are in the air between two steps, the heels kick up and the elbows bend.
const RUN_ON_SPEED = 2;
const RUN_OFF_SPEED = 1.8;
const RUN_BLEND_TIME = 0.2; // s
const SPRINT_SPEED = 5; // the values below go from the first at RUN_ON_SPEED to the second here
const RUN_DUTY = [0.4, 0.3]; // share of a cycle a foot is planted; walking 0.5
const RUN_STANCE = [0.56, 0.8]; // m the planted foot travels back under the body
const RUN_LAND_AHEAD = 0.35; // share of that in front of the hip
const RUN_HEEL_LIFT = [0.24, 0.42]; // m
const RUN_HIP_DROP = 0.08; // m, the knees stay bent
const WALK_HIP_DROP = 0.035; // m, softens the dip when the front foot lands
const RUN_BOUNCE = 0.035; // m up and down
const RUN_LEAN = 0.1; // rad, on top of the lean of a fast walk
const RUN_TWIST = 0.16; // rad, shoulders against the legs
const MAX_CADENCE = 3.2; // cycles per second
const MOVING_SPEED = 0.4;
const TURN_RATE = 12; // 1/s, easing toward the wanted heading
const MAX_TURN_SPEED = 9; // rad/s
const FACE_TURN_RATE = 8; // flag runner toward its seeker

const SQUAT_DROP = 0.36; // m the hips go down at a full squat
const HOLD_BLEND_TIME = 0.15;

// Tackle / wrap.
const TACKLE_BLEND_IN = 0.12;
const TACKLE_BLEND_OUT = 0.25;
const TACKLE_HOLD = 0.45; // s after the last flagged tick, so that one press is a visible wrap
const TACKLE_RANGE = 1.6; // m between centres; further apart the wrap is over
const TACKLE_TURN_SPEED = 16;
const WRAP_BODY_GAP = 0.44; // m between the two bodies while wrapped
const WRAP_BACK = 0.19; // m from the partner's spine to the hands behind it
const MAX_LUNGE = 0.5;

// Flag runner and seekers. Distances between centres.
const RUNNER_SQUAT_FAR = 6;
const RUNNER_SQUAT_NEAR = 1.5;
const SEEKER_READY_FAR = 4;
const SEEKER_READY_NEAR = 1.6;
const SEEKER_FACE_RANGE = 2.6; // seekers square up to the runner inside this
const STAND_GRAB_RANGE = 1.3;
const JUMP_GRAB_RANGE = 2.4;
const STAND_GRAB_TIME = 0.7;
const JUMP_GRAB_TIME = 0.85;
const CLOSE_JUMP_CHANCE = 0.35; // share of jumps among the attempts from close range
const CLOSING_SPEED = 0.2; // m/s real, approach needed for a jump from further out
const CATCH_GRAB_LEAD = 0.6 * STAND_GRAB_TIME; // the hand is at the flag this long after the grab began
const GRAB_COOLDOWN = 0.5;
const GRAB_COOLDOWN_SPREAD = 0.5;
const JUMP_HEIGHT = 0.35;
const FLAG_GRIP = 0.2; // m down the sock where hands go for it
// Keeping the two bodies out of each other: they touch at 0.8 m, less than two leaning figures need.
const DUEL_CLOSE_FAR = 1.4; // from here on both straighten up ...
const DUEL_CLOSE_NEAR = 0.8; // ... completely here
const STAND_GRAB_BESIDE = 0.5; // m beside the runner's centre the seeker's body goes past
const JUMP_GRAB_BESIDE = 0.6;
const GRAB_SHORT = 0.35; // m the seeker's hips stop before the runner's
const GRAB_WAY_BESIDE = 0.8; // m beside the runner's centre the hand goes past
const EVADE_SHIFT = 0.18; // m the runner's body gives way to the other side
const EVADE_TAU = 0.07; // s
// The flag runner's hands keep the seekers off at their shoulders.
const PUSH_FAR = 1.7; // from here on the hands go to the seeker's shoulders ...
const PUSH_NEAR = 1.15; // ... and are there
const PUSH_TAU = 0.08; // s
const PUSH_GAP = 0.06; // m from the hand's centre to the shoulder
const PUSH_BACK = 0.09; // m a hand draws back between two shoves
const PUSH_RATE = 9; // rad/s, left and right take turns
const PUSH_LEAN = 0.16; // rad a seeker is bent back by a shove
const BACK_ARM_SIDE = -1; // the arm the flag runner has at the back with the one arm handicap: the right one
const BACK_ARM_TIME = 0.5; // s to put it there
const MAX_SEPARATION = 0.6; // m a seeker's body is moved off the runner's at most
const SEPARATION_TAU = 0.04; // s
const SEPARATION_SPEED = 4; // m/s at most

// Start of the game: down on one knee with the stick on the grass at "Sticks down!", a sprinter's
// set position with one hand at the stick at "Ready!", up and away at "Sticks up!". The knee on the
// grass is on the side of the stick hand. Metres in the figure's own frame, x toward that hand.
const START_DOWN_TIME = 0.55; // s to get down on the knee and lay down the stick
const START_KNEEL_TIME = 1.1; // s until the upper body is up again
const START_SET_TIME = 0.6;
const START_UP_TIME = 0.4; // short: the players can run from "Sticks up!" on
const START_FRONT_FOOT_Z = 0.4;
const START_BACK_FOOT_Z = -0.46;
const START_FOOT_OUT = 0.03; // m each foot is further out than its hip
const START_STEP_LIFT = 0.07; // m a foot is lifted while it steps to its place and back
const START_STICK_Z = 0.25; // middle of the stick
const START_STICK_YAW = 0.35; // rad toward the hand
const START_HAND_UP = 0.045; // m from the lying stick up to the middle of the hand
const START_CARRY_REACH = 0.565; // m from the shoulder to the hand while it carries the stick down and up
const START_LAY_LEAN = 1.38; // rad, to reach the grass
const START_ARM_BACK = 0.35; // rad, the free arm in the set position ...
const START_ARM_BEND = 1.0; // ... and its elbow
// Kneeling and set position:
const START_HIP_Y = [0.5, 0.6];
const START_HIP_Z = [0, 0.1];
const START_LEAN = [0.2, 1.55];
const START_TWIST = [0, 0.25]; // stick shoulder down
const START_BACK_FOOT_PITCH = [1.2, 1.0];

// Beat immunity.
const SHIELD_POP_TIME = 0.2;
const SHIELD_PERIOD_MS = 2000; // same pulse as the 2D badge
const SHIELD_ICON_WIDTH = 0.62;
const SHIELD_ICON_HEIGHT = 0.73;
const SHIELD_ICON_UP = 0.48; // m from the crown to the middle of the icon
const SHIELD_NAME_UP = SHIELD_ICON_UP + SHIELD_ICON_HEIGHT / 2 + 0.05; // m from the crown to a name above it
const NAME_UP = 0.13; // m from the crown to a name without the icon
const DOME_Y = 0.98;

const GHOST_OPACITY = 0.4;
const RING_Y = 0.04;

const DARK = '#222222';
const FLAG_COLOUR = '#ffffff';
const STICK_COLOUR = '#dcdcdc';

// Shared geometries, built once.
const GEO = {
  shorts: new THREE.BoxGeometry(0.4, 0.26, 0.26),
  torso: new THREE.CapsuleGeometry(0.17, 0.26, 4, 10),
  neck: new THREE.CylinderGeometry(0.066, 0.078, 0.16, 12),
  upperArm: new THREE.CapsuleGeometry(0.06, 0.2, 3, 8),
  forearm: new THREE.CapsuleGeometry(0.052, 0.18, 3, 8),
  hand: new THREE.SphereGeometry(0.06, 8, 6),
  thigh: new THREE.CapsuleGeometry(0.09, 0.28, 3, 8),
  shin: new THREE.CapsuleGeometry(0.072, 0.26, 3, 8),
  sock: new THREE.CylinderGeometry(0.078, 0.078, 0.14, 8),
  shoe: new THREE.BoxGeometry(0.12, 0.08, 0.25),
  flag: new THREE.CylinderGeometry(0.038, 0.06, 0.32, 8),
  flagEnd: new THREE.SphereGeometry(0.088, 10, 8),
  stick: new THREE.CylinderGeometry(STICK_RADIUS, STICK_RADIUS, STICK_LENGTH, 8).rotateX(Math.PI / 2),
  selectRing: new THREE.RingGeometry(0.5, 0.64, 32),
  immuneRing: new THREE.RingGeometry(0.7, 0.9, 36),
  dome: new THREE.SphereGeometry(1, 24, 16),
};

// Lambert materials per colour: a solid and a ghost (knocked-out) variant, shared by figures.
const materialCache = new Map();

function bodyMaterial(colour, ghost) {
  let entry = materialCache.get(colour);
  if (!entry) {
    const solid = new THREE.MeshLambertMaterial({ color: colour });
    const ghostMat = new THREE.MeshLambertMaterial({
      color: colour, transparent: true, opacity: GHOST_OPACITY, depthWrite: false,
    });
    entry = { solid: solid, ghost: ghostMat };
    materialCache.set(colour, entry);
  }
  return ghost ? entry.ghost : entry.solid;
}

function flatMaterial(order) {
  return new THREE.MeshBasicMaterial({
    color: '#ffffff', transparent: true, opacity: 0.85, depthWrite: false, side: THREE.DoubleSide,
    polygonOffset: true, polygonOffsetFactor: -2 - order, polygonOffsetUnits: -2 - order,
  });
}

// Shared by all figures: only one player is selected, and all shields pulse in step.
const selectMaterial = flatMaterial(0);
const immuneRingMaterial = flatMaterial(1);

// Bubble with a bright rim: nearly clear where it faces the camera, so the player stays readable.
const domeMaterial = new THREE.ShaderMaterial({
  transparent: true,
  depthWrite: false,
  uniforms: {
    uColour: { value: new THREE.Color('#808080') },
    uPulse: { value: 0 },
  },
  vertexShader: `
    varying vec3 vNormal;
    varying vec3 vView;
    void main() {
      vec4 mv = modelViewMatrix * vec4(position, 1.0);
      vNormal = normalize(normalMatrix * normal);
      vView = normalize(-mv.xyz);
      gl_Position = projectionMatrix * mv;
    }`,
  fragmentShader: `
    uniform vec3 uColour;
    uniform float uPulse;
    varying vec3 vNormal;
    varying vec3 vView;
    void main() {
      float edge = 1.0 - abs(dot(normalize(vNormal), normalize(vView)));
      float rim = edge * edge * edge;
      vec3 colour = mix(uColour, vec3(1.0), 0.25 + 0.65 * rim);
      float alpha = mix(0.10, 0.24, uPulse) + rim * mix(0.45, 0.95, uPulse);
      gl_FragColor = vec4(colour, min(alpha, 1.0));
      #include <colorspace_fragment>
    }`,
});

// Shield badge, same outline as drawImmunityShield in rendering.js.
let iconCanvas = null;
let iconMaterial = null;
let shieldColour = '';

function shieldIconMaterial() {
  if (!iconMaterial) {
    iconCanvas = document.createElement('canvas');
    iconCanvas.width = 128;
    iconCanvas.height = Math.round(128 * SHIELD_ICON_HEIGHT / SHIELD_ICON_WIDTH);
    const texture = new THREE.CanvasTexture(iconCanvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    iconMaterial = new THREE.SpriteMaterial({ map: texture, transparent: true, depthWrite: false, fog: false });
  }
  return iconMaterial;
}

function drawShieldIcon(colour) {
  const ctx = iconCanvas.getContext('2d');
  const w = iconCanvas.width;
  const h = iconCanvas.height;
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.clearRect(0, 0, w, h);
  ctx.translate(w / 2, h / 2);
  ctx.lineJoin = 'round';
  function outline(halfW, halfH) {
    ctx.beginPath();
    ctx.moveTo(-halfW, -halfH);
    ctx.lineTo(halfW, -halfH);
    ctx.lineTo(halfW, halfH * 0.15);
    ctx.quadraticCurveTo(halfW, halfH * 0.7, 0, halfH);
    ctx.quadraticCurveTo(-halfW, halfH * 0.7, -halfW, halfH * 0.15);
    ctx.closePath();
  }
  const halfW = w / 2 - 7;
  const halfH = h / 2 - 7;
  outline(halfW, halfH);
  ctx.fillStyle = colour;
  ctx.fill();
  // Lit left half: reads as a bevelled shield and lifts the grey off the grass.
  ctx.save();
  ctx.clip();
  ctx.fillStyle = 'rgba(255, 255, 255, 0.28)';
  ctx.fillRect(-w / 2, -h / 2, w / 2, h);
  ctx.restore();
  ctx.lineWidth = 12;
  ctx.strokeStyle = '#2b2b2b';
  ctx.stroke();
  outline(halfW - 11, halfH - 12);
  ctx.lineWidth = 7;
  ctx.strokeStyle = '#f2f2f2';
  ctx.stroke();
  iconMaterial.map.needsUpdate = true;
}

/** Colour and pulse of everything that shows immunity. */
function updateShieldLook(colour, nowMs) {
  if (colour !== shieldColour) {
    shieldColour = colour;
    domeMaterial.uniforms.uColour.value.set(colour);
    // Lighter than the badge: plain grey disappears on the grass.
    immuneRingMaterial.color.set(colour).lerp(_white, 0.55);
    drawShieldIcon(colour);
  }
  const tri = 1 - Math.abs(((nowMs % SHIELD_PERIOD_MS) / (SHIELD_PERIOD_MS / 2)) - 1);
  domeMaterial.uniforms.uPulse.value = tri;
  immuneRingMaterial.opacity = 0.5 + 0.5 * tri;
  iconMaterial.opacity = 0.78 + 0.22 * tri;
}

function makeGroundRing(geometry, material, order) {
  const ring = new THREE.Mesh(geometry, material);
  ring.rotation.x = -Math.PI / 2;
  ring.position.y = RING_Y + 0.003 * order;
  ring.renderOrder = 1 + order;
  ring.visible = false;
  return ring;
}

/** Builds one figure facing local +Z, feet at y = 0. Pose it with updateFigure. */
export function createFigure() {
  const slots = { jersey: [], shorts: [], skin: [], band: [], dark: [], flag: [], stick: [] };
  const casters = [];

  // Only the parts that shape the shadow cast one: the rest would just cost draw calls.
  function part(geometry, slot, parent, x, y, z, casts) {
    const mesh = new THREE.Mesh(geometry, bodyMaterial(DARK, false));
    mesh.position.set(x || 0, y || 0, z || 0);
    slots[slot].push(mesh);
    if (casts) {
      mesh.castShadow = true;
      casters.push(mesh);
    }
    parent.add(mesh);
    return mesh;
  }

  // root: at the 2D position, never rotates; holds the ground markers.
  const root = new THREE.Group();
  // body: heading and the cosmetic lunge offset.
  const body = new THREE.Group();
  root.add(body);

  const hips = new THREE.Group();
  hips.position.y = HIP_Y;
  body.add(hips);
  part(GEO.shorts, 'shorts', hips, 0, 0.02, 0, true);
  // The flag: a ball in a sock, hung from the back of the shorts so that it can swing.
  const flagPivot = new THREE.Group();
  flagPivot.position.set(0, 0.04, -0.13);
  hips.add(flagPivot);
  part(GEO.flag, 'flag', flagPivot, 0, -0.16, 0);
  part(GEO.flagEnd, 'flag', flagPivot, 0, -0.34, 0);

  // Turned about its middle, between the thighs.
  const stick = new THREE.Group();
  stick.position.y = STICK_Y;
  stick.rotation.order = 'YXZ';
  hips.add(stick);
  part(GEO.stick, 'stick', stick, 0, 0, 0);

  // Torso pivots at the hips so the lean does not move the legs.
  const torso = new THREE.Group();
  hips.add(torso);
  const chest = part(GEO.torso, 'jersey', torso, 0, 0.3, 0, true);
  chest.scale.set(1.3, 1, 0.82);
  const neck = part(GEO.neck, 'skin', torso, 0, 0.6, 0);
  const head = new THREE.Group();
  head.position.y = HEAD_Y;
  torso.add(head);
  const face = createHead(GHOST_OPACITY);
  head.add(face.group);
  slots.band.push(face.band);

  function arm(side) {
    const shoulder = new THREE.Group();
    shoulder.position.set(side * SHOULDER_X, SHOULDER_Y, 0);
    torso.add(shoulder);
    part(GEO.upperArm, 'jersey', shoulder, 0, -UPPER_ARM_LEN * 0.5, 0, true);
    const elbow = new THREE.Group();
    elbow.position.y = -UPPER_ARM_LEN;
    shoulder.add(elbow);
    part(GEO.forearm, 'skin', elbow, 0, -0.13, 0, true);
    const hand = part(GEO.hand, 'skin', elbow, 0, -FOREARM_LEN, 0);
    // grip, hold, push: how much the hand is at the stick, at a held ball and at a seeker's shoulder (pushAt, in torso space), 0..1
    return { shoulder: shoulder, elbow: elbow, hand: hand, side: side, grip: 0, hold: 0, push: 0, pushAt: new THREE.Vector3() };
  }

  function leg(side) {
    const hip = new THREE.Group();
    hip.position.set(side * HIP_X, 0, 0);
    hip.rotation.order = 'ZXY'; // spread first, then the swing in the spread plane
    hips.add(hip);
    part(GEO.thigh, 'skin', hip, 0, -0.2, 0, true);
    const knee = new THREE.Group();
    knee.position.y = -THIGH_LEN;
    hip.add(knee);
    part(GEO.shin, 'skin', knee, 0, -0.18, 0, true);
    part(GEO.sock, 'dark', knee, 0, -SHIN_LEN + 0.07, 0);
    const ankle = new THREE.Group();
    ankle.position.y = -SHIN_LEN;
    knee.add(ankle);
    const shoe = part(GEO.shoe, 'dark', ankle, 0, -0.02, 0.05);
    return { hip: hip, knee: knee, ankle: ankle, shoe: shoe, side: side };
  }

  // Facing +Z, the figure's left is +X.
  const armL = arm(1);
  const armR = arm(-1);
  const legL = leg(1);
  const legR = leg(-1);

  const selectRing = makeGroundRing(GEO.selectRing, selectMaterial, 0);
  const immuneRing = makeGroundRing(GEO.immuneRing, immuneRingMaterial, 1);
  root.add(selectRing);
  root.add(immuneRing);
  const dome = new THREE.Mesh(GEO.dome, domeMaterial);
  dome.renderOrder = 3;
  dome.visible = false;
  root.add(dome);
  const icon = new THREE.Sprite(shieldIconMaterial());
  icon.renderOrder = 4;
  icon.visible = false;
  root.add(icon);

  return {
    root: root, body: body, hips: hips, torso: torso, neck: neck, head: head, face: face,
    flagPivot: flagPivot, stick: stick, arms: [armL, armR], legs: [legL, legR], slots: slots, casters: casters,
    selectRing: selectRing, immuneRing: immuneRing, dome: dome, icon: icon,
    // Look and animation state.
    jerseyColour: '', shortsColour: '', bandColour: '', skinColour: '', scale: 1,
    ghost: null, isFlagRunner: false, styledId: null, seed: 1,
    yaw: 0, headingSet: false, headX: 0, headY: 0, gaitX: 0, gaitY: 0, phase: 0, running: false, runBlend: 0, idle: 0,
    near: 0, // smoothed closeness of the duel flag runner <-> seeker, 0..1
    close: 0, // the same for body contact
    backArm: 0, // 0..1, the flag runner has one arm at the back
    evade: 0, // -1..1, the flag runner's body gives way to a seeker
    separation: 0, // m the body is moved off the flag runner's
    ballShiftX: 0, ballShiftZ: 0, // m the held ball is moved out of the body, in torso space
    holdSide: 1, holdTarget: new THREE.Vector3(0, 1.2, 0.5), holdValid: false,
    stickSide: 1, riding: false, // the hand for the stick (1 left, -1 right); fast enough to hold it
    twoHands: 0, caughtTimer: 0, hadBall: false,
    // Ball caught with the chest: s since the catch (-1: none), s until the hit, where it was drawn at the catch.
    hugTime: -1, hugFlight: 0, hugFrom: new THREE.Vector3(),
    catching: 0, catchPoint: new THREE.Vector3(), // hands on their way to a ball, and where it is
    // Tackle: partner is the other figure, for the tackler as well as for the tackled.
    partner: null, tackling: 0, tacklingTimer: 0, tackled: 0, tackledTimer: 0,
    // Flag catch attempt: 0 none, 1 standing, 2 jumping.
    attempt: 0, attemptTime: 0, attemptSide: 1, cooldown: 0,
    runnerDist: -1, closing: 0,
    flagX: 0, flagY: 0, flagZ: 0, runnerX: 0, runnerZ: 0, // last seen, to finish an attempt
    // Start of the game: weight of the pose, s since "Sticks down!", from kneeling (0) to set (1).
    start: 0, startTime: 0, startSet: 0, startCarrying: false, // the stick is in the hand, going down or up
    headForward: 0, headDown: 0,
    shield: 0,
    player: null, seen: 0, posed: 0,
  };
}

function setSlot(figure, slot, colour, ghost) {
  const mat = bodyMaterial(colour, ghost);
  const list = figure.slots[slot];
  for (let i = 0; i < list.length; i++) list[i].material = mat;
}

/** Colours of a figure; touches the materials only when something about its look changed. */
function applyLook(figure, player, frame, isFlagRunner) {
  const colors = frame.colors;
  const ghost = !!player.is_knocked_out;
  let jersey;
  let shorts;
  let band;
  if (isFlagRunner) {
    jersey = colors.flagRunner;
    shorts = colors.flagRunner;
    band = colors.flagRunner;
  } else {
    jersey = teamLetter(player.team) === 'A' ? colors.teamA : colors.teamB;
    const role = roleName(player);
    band = colors[role] || '#dddddd';
    shorts = band;
  }
  const id = String(player.id !== undefined ? player.id : FLAG_RUNNER_ID);
  if (figure.styledId !== id) {
    // Seekers and the flag runner have no entry: they cannot be edited in the game room.
    const chosen = State.looks[id];
    const h = lookSeed(State.roomId, chosen ? chosen.key : id);
    const look = createLook(h, chosen && chosen.appearance);
    figure.seed = h || 1;
    figure.stickSide = h % 5 === 0 ? -1 : 1; // most throw with the right hand
    figure.face.setLook(look);
    figure.skinColour = look.skin;
    figure.scale = heightOf(look) / 100 / FIGURE_HEIGHT;
    figure.body.scale.setScalar(figure.scale);
    figure.dome.position.y = DOME_Y * figure.scale;
    figure.icon.position.y = FIGURE_HEIGHT * figure.scale + SHIELD_ICON_UP;
  }
  const ghostChanged = figure.ghost !== ghost;
  if (!ghostChanged && figure.styledId === id && figure.jerseyColour === jersey
      && figure.shortsColour === shorts && figure.bandColour === band
      && figure.isFlagRunner === isFlagRunner) {
    return;
  }
  figure.styledId = id;
  figure.jerseyColour = jersey;
  figure.shortsColour = shorts;
  figure.bandColour = band;
  figure.isFlagRunner = isFlagRunner;
  figure.ghost = ghost;
  setSlot(figure, 'jersey', jersey, ghost);
  setSlot(figure, 'shorts', shorts, ghost);
  setSlot(figure, 'band', band, ghost);
  setSlot(figure, 'skin', figure.skinColour, ghost);
  setSlot(figure, 'dark', DARK, ghost);
  setSlot(figure, 'flag', FLAG_COLOUR, ghost);
  setSlot(figure, 'stick', STICK_COLOUR, ghost);
  figure.face.setGhost(ghost);
  figure.face.band.visible = !isFlagRunner;
  figure.flagPivot.visible = isFlagRunner;
  figure.stick.visible = !isFlagRunner;
  for (let i = 0; i < figure.casters.length; i++) figure.casters[i].castShadow = !ghost;
}

function wrapAngle(a) {
  while (a > Math.PI) a -= Math.PI * 2;
  while (a < -Math.PI) a += Math.PI * 2;
  return a;
}

function clamp(v, lo, hi) {
  return v < lo ? lo : (v > hi ? hi : v);
}

/** 0 at e0, 1 at e1 (e1 may be smaller than e0), eased at both ends. */
function ramp(e0, e1, v) {
  const t = clamp((v - e0) / (e1 - e0), 0, 1);
  return t * t * (3 - 2 * t);
}

/** Squared distance (m²) between two figures. */
function distanceSq(a, b) {
  const dx = a.root.position.x - b.root.position.x;
  const dz = a.root.position.z - b.root.position.z;
  return dx * dx + dz * dz;
}

/** Yaw of a figure that looks along (dx, dy) on the pitch. */
function yawOf(dx, dy) {
  return Math.atan2(dx, dy);
}

/** Repeatable pseudo-random number in 0..1, one sequence per figure. */
function nextRandom(figure) {
  figure.seed = (Math.imul(figure.seed, 1664525) + 1013904223) >>> 0;
  return figure.seed / 4294967296;
}

// Temps for the hot path.
const _white = new THREE.Color('#ffffff');
const _target = new THREE.Vector3();
const _dir = new THREE.Vector3();
const _pole = new THREE.Vector3();
const _ax = new THREE.Vector3();
const _ay = new THREE.Vector3();
const _az = new THREE.Vector3();
const _m = new THREE.Matrix4();
const _toTorso = new THREE.Matrix4();
const _qIk = new THREE.Quaternion();
const _qBend = new THREE.Quaternion();
const _qTorso = new THREE.Quaternion();
const _grip = new THREE.Vector3();
const _hug = new THREE.Vector3();
const _euler = new THREE.Euler();
const _xAxis = new THREE.Vector3(1, 0, 0);
const _footZ = [0, 0];
const _footX = [0, 0];
const _ankleY = [0, 0];
const _footPitch = [0, 0];

// What the current figure's actions add to its running pose; reset for every figure.
const pose = {
  squat: 0, wide: 0, leanX: 0, leanZ: 0, twist: 0,
  split: 0, splitSide: 1, // one foot forward (side) and one back, m
  offX: 0, offZ: 0, // body offset on the pitch, m
  past: 0, // 0..1, a seeker's body goes past the flag runner's side
  hop: 0, pitch: 0, air: 0, // jump: height, whole-body pitch, legs trailing
  guard: 0, wrap: 0, grab: 0, reach: 0,
  evade: 0, evadeSide: 1, // the flag runner's arm on this side makes room for a seeker coming past
  runs: 0, // 0 walking .. 1 running
  ready: 0, // free hands in front of the body
  hug: 0, hugHands: 0, hugBounce: 0, // ball at the chest (0..1), hands over it (0..1), just hit and coming off it (0..1)
  start: 0, startSet: 0, startRest: 0, // start of the game; startRest: stick hand on the knee
};

/**
 * Two-bone reach toward a point in torso space, stopping `gap` short of it: sets the shoulder
 * quaternion into _qIk and returns the elbow bend angle (positive = bent). The elbow juts
 * toward (outward, up, forward).
 */
function solveReach(arm, target, gap, outward, up, forward) {
  _dir.set(target.x - arm.side * SHOULDER_X, target.y - SHOULDER_Y, target.z);
  let dist = _dir.length();
  if (dist < 1e-4) _dir.set(0, -1, 0.3);
  _dir.normalize();
  const maxReach = UPPER_ARM_LEN + FOREARM_LEN - 0.001;
  dist = Math.min(Math.max(dist - gap, 0.2), maxReach);
  const l1 = UPPER_ARM_LEN;
  const l2 = FOREARM_LEN;
  const cosElbow = (l1 * l1 + l2 * l2 - dist * dist) / (2 * l1 * l2);
  const bend = Math.PI - Math.acos(clamp(cosElbow, -1, 1));
  const cosAlpha = (l1 * l1 + dist * dist - l2 * l2) / (2 * l1 * dist);
  const alpha = Math.acos(clamp(cosAlpha, -1, 1));

  // Limb frame: -Y along the reach direction; the elbow juts toward -Z, so aim -Z at the pole.
  _ay.copy(_dir).negate();
  _pole.set(arm.side * outward, up, forward);
  _pole.addScaledVector(_ay, -_pole.dot(_ay));
  if (_pole.lengthSq() < 1e-6) {
    _pole.set(0, 0, -1).addScaledVector(_ay, _ay.z);
  }
  _az.copy(_pole).normalize().negate();
  _ax.crossVectors(_ay, _az);
  _m.makeBasis(_ax, _ay, _az);
  _qIk.setFromRotationMatrix(_m);
  // Swing the upper arm off the line by alpha; the elbow bend brings the hand back onto it.
  _qBend.setFromAxisAngle(_xAxis, alpha);
  _qIk.multiply(_qBend);
  return bend;
}

/** Two-bone leg to a foot position relative to the figure (m); hipY is the hip joint height. */
function poseLeg(leg, outward, ankleY, footZ, hipY, pitch, footPitch) {
  const down = Math.max(0.05, hipY - ankleY);
  const spread = Math.atan2(outward, down);
  const plane = Math.sqrt(down * down + outward * outward);
  const l1 = THIGH_LEN;
  const l2 = SHIN_LEN;
  const dist = clamp(Math.sqrt(plane * plane + footZ * footZ), 0.2, l1 + l2 - 0.002);
  const knee = Math.PI - Math.acos(clamp((l1 * l1 + l2 * l2 - dist * dist) / (2 * l1 * l2), -1, 1));
  const thigh = Math.atan2(footZ, plane)
    + Math.acos(clamp((l1 * l1 + dist * dist - l2 * l2) / (2 * l1 * dist), -1, 1));
  leg.hip.rotation.x = -(thigh + pitch); // the hips' own pitch must not move the feet
  leg.hip.rotation.z = leg.side * spread;
  leg.knee.rotation.x = knee;
  leg.ankle.rotation.x = footPitch - (knee - thigh);
  leg.ankle.rotation.z = -leg.side * spread;
}

/** 0..1 weight that rises while the timer runs and falls afterwards. */
function blendWeight(weight, active, dt, timeIn, timeOut) {
  return active ? Math.min(1, weight + dt / timeIn) : Math.max(0, weight - dt / timeOut);
}

/** Blends the tackling and tackled poses in and out, and drops the partner once both are over. */
function updateTackleState(figure, player, dt) {
  const partner = figure.partner;
  figure.tacklingTimer = player.is_tackling && partner ? TACKLE_HOLD : Math.max(0, figure.tacklingTimer - dt);
  figure.tackledTimer = player.is_tackled ? TACKLE_HOLD : Math.max(0, figure.tackledTimer - dt);
  if (partner) {
    const dx = partner.root.position.x - figure.root.position.x;
    const dz = partner.root.position.z - figure.root.position.z;
    // They ran apart, or the other one left the pitch: let go at once.
    if (!partner.root.visible || dx * dx + dz * dz > TACKLE_RANGE * TACKLE_RANGE) {
      figure.tacklingTimer = 0;
      if (!player.is_tackled) figure.tackledTimer = 0;
    }
  }
  figure.tackling = blendWeight(figure.tackling, figure.tacklingTimer > 0, dt, TACKLE_BLEND_IN, TACKLE_BLEND_OUT);
  figure.tackled = blendWeight(figure.tackled, figure.tackledTimer > 0, dt, TACKLE_BLEND_IN, TACKLE_BLEND_OUT);
  if (figure.tackling === 0 && figure.tackled === 0) figure.partner = null;
}

/**
 * Starts and advances a seeker's attempts to catch the flag. In a replay `grab` ({ playerId,
 * inSeconds, side }) says who catches it and when, so that the hand is at the flag at that moment;
 * side 1 or -1: the way round the runner, as attemptSide.
 */
function updateAttempt(figure, player, ctx, dt, grab) {
  const runner = ctx && ctx.runner;
  figure.cooldown = Math.max(0, figure.cooldown - dt);
  let dist = -1;
  let dx = 0;
  let dz = 0;
  if (runner && runner.root.visible) {
    dx = runner.root.position.x - figure.root.position.x;
    dz = runner.root.position.z - figure.root.position.z;
    dist = Math.sqrt(dx * dx + dz * dz);
    figure.flagX = ctx.flag.x;
    figure.flagY = ctx.flag.y;
    figure.flagZ = ctx.flag.z;
    figure.runnerX = runner.root.position.x;
    figure.runnerZ = runner.root.position.z;
    if (dt > 0) {
      const speed = figure.runnerDist < 0 ? 0 : clamp((figure.runnerDist - dist) / dt, -8, 8);
      figure.closing += (speed - figure.closing) * (1 - Math.exp(-dt / 0.15));
    }
  } else {
    figure.closing = 0;
  }
  figure.runnerDist = dist;

  const catchIn = grab && dist >= 0 && grab.playerId === player.id ? grab.inSeconds : Infinity;
  if (catchIn <= CATCH_GRAB_LEAD) {
    if (!figure.attempt) {
      startAttempt(figure, ctx, 1, dx, dz, dist);
      figure.attemptSide = grab.side;
    }
    figure.attemptTime = CATCH_GRAB_LEAD - catchIn;
    return;
  }
  if (figure.attempt) {
    figure.attemptTime += dt;
    if (figure.attemptTime >= (figure.attempt === 2 ? JUMP_GRAB_TIME : STAND_GRAB_TIME)) {
      figure.attempt = 0;
      figure.cooldown = GRAB_COOLDOWN + GRAB_COOLDOWN_SPREAD * nextRandom(figure);
    }
    return;
  }
  if (catchIn < CATCH_GRAB_LEAD + JUMP_GRAB_TIME + 0.1) return; // no time for another one before it
  if (dist < 0 || dt === 0 || figure.cooldown > 0 || player.is_knocked_out || figure.tackling > 0) return;
  let kind = 0;
  if (dist <= STAND_GRAB_RANGE) kind = nextRandom(figure) < CLOSE_JUMP_CHANCE ? 2 : 1;
  else if (dist <= JUMP_GRAB_RANGE && figure.closing > CLOSING_SPEED) kind = 2;
  if (kind) startAttempt(figure, ctx, kind, dx, dz, dist);
}

/** (dx, dz): from the seeker to the runner, `dist` m long. */
function startAttempt(figure, ctx, kind, dx, dz, dist) {
  figure.attempt = kind;
  figure.attemptTime = 0;
  // Go round the side on which the flag is nearer; behind the runner either side will do.
  const lateral = ((ctx.flag.x - figure.runnerX) * dz - (ctx.flag.z - figure.runnerZ) * dx) / Math.max(dist, 0.01);
  if (Math.abs(lateral) > 0.05) figure.attemptSide = lateral > 0 ? 1 : -1;
  else figure.attemptSide = nextRandom(figure) < 0.5 ? 1 : -1;
}

/** Turns the figure: toward its opponent if it has one, else where it runs. */
function updateHeading(figure, player, held, frame, ctx, dt, timeRatio) {
  const vel = player.velocity || player.vel;
  const blend = 1 - Math.exp(-dt / HEADING_TAU);
  figure.headX += ((vel ? vel.x * timeRatio : 0) - figure.headX) * blend;
  figure.headY += ((vel ? vel.y * timeRatio : 0) - figure.headY) * blend;

  let target = null;
  let rate = TURN_RATE;
  let maxSpeed = MAX_TURN_SPEED;
  const x = figure.root.position.x;
  const z = figure.root.position.z;
  if (frame.startCall) {
    target = 0; // from the starting sideline into the pitch
  } else if (figure.tackling > 0 && figure.partner) {
    target = yawOf(figure.partner.root.position.x - x, figure.partner.root.position.z - z);
    rate = 2 * TURN_RATE;
    maxSpeed = TACKLE_TURN_SPEED;
  } else if (figure.isFlagRunner && ctx && ctx.seeker) {
    target = yawOf(ctx.seeker.root.position.x - x, ctx.seeker.root.position.z - z);
    rate = FACE_TURN_RATE;
  } else if (figure.attempt
      || (figure.runnerDist >= 0 && figure.runnerDist < SEEKER_FACE_RANGE && !player.is_knocked_out)) {
    target = yawOf(figure.runnerX - x, figure.runnerZ - z);
  } else if (figure.tackled > 0) {
    target = null;
  } else if (figure.headX * figure.headX + figure.headY * figure.headY > MOVING_SPEED * MOVING_SPEED) {
    target = yawOf(figure.headX, figure.headY);
  } else if (player.id !== undefined && player.id === frame.localPlayerId && player.direction) {
    const d = player.direction;
    if (d.x * d.x + d.y * d.y > 1e-8) target = yawOf(d.x, d.y);
  }
  // Standing with a ball: it is in front, where both hands reach it.
  if (target === null && held && figure.tackled === 0) target = yawOf(held.x - x, held.y - z);
  if (target === null) return;
  const step = wrapAngle(target - figure.yaw) * (1 - Math.exp(-rate * dt));
  figure.yaw = wrapAngle(figure.yaw + clamp(step, -maxSpeed * dt, maxSpeed * dt));
}

/** Whether the player may take this free ball: nobody reaches for a dodgeball that would beat them. */
function mayCatch(player, ball) {
  const role = roleName(player);
  const own = ball.possession_team !== null && ball.possession_team !== undefined
    && teamLetter(ball.possession_team) === teamLetter(player.team);
  if (isDodgeball(ball)) return role === 'beater' && (own || ball.possession_team === null || ball.possession_team === undefined);
  if (ball.is_dead) return role === 'keeper' && own;
  return role === 'chaser' || role === 'keeper';
}

/** Sends both hands to a ball that is about to arrive (or be run over), and keeps them there after the catch. */
function updateCatch(figure, player, held, ctx, frame, dt, timeRatio) {
  if (held && !figure.hadBall) figure.caughtTimer = CATCH_HOLD;
  else figure.caughtTimer = Math.max(0, figure.caughtTimer - dt);
  figure.hadBall = !!held;

  let soonest = CATCH_LEAD;
  let found = false;
  const balls = ctx && ctx.balls;
  if (balls && !held && !player.has_ball && !player.is_knocked_out && figure.tackling === 0) {
    const vel = player.drawn_velocity || player.velocity;
    for (const key in balls) {
      const ball = balls[key];
      if (!ball || isHeld(ball) || !mayCatch(player, ball)) continue;
      const pos = ball.position;
      const dx = pos.x - figure.root.position.x;
      const dy = pos.y - figure.root.position.z;
      const vx = ((ball.velocity ? ball.velocity.x : 0) - (vel ? vel.x : 0)) * timeRatio;
      const vy = ((ball.velocity ? ball.velocity.y : 0) - (vel ? vel.y : 0)) * timeRatio;
      const v2 = vx * vx + vy * vy;
      let time = 0;
      if (v2 > 1) {
        time = -(dx * vx + dy * vy) / v2; // of the closest approach
        if (time < 0) continue; // moving apart, e.g. just thrown
      }
      const mx = dx + vx * time;
      const my = dy + vy * time;
      if (time > soonest || mx * mx + my * my > CATCH_MISS * CATCH_MISS) continue;
      soonest = time;
      found = true;
      const height = frame.ballHeight ? frame.ballHeight(ball.id !== undefined ? ball.id : key) : 1.1;
      figure.catchPoint.set(pos.x, height, pos.y);
    }
  }
  figure.catching = blendWeight(figure.catching, found, dt, GRIP_TIME, GRIP_TIME);
  return found;
}

/** Starts and advances a catch with the chest (`held.caught`, see balls.js) and sets its weights in `pose`. */
function updateHug(figure, held, frame, dt) {
  pose.hug = 0;
  pose.hugHands = 0;
  pose.hugBounce = 0;
  if (frame.restart) figure.hugTime = -1;
  if (held && held.caught) {
    const { x, height, y, speed } = held.caught;
    const way = Math.hypot(x - figure.root.position.x, y - figure.root.position.z) - CHEST_FRONT * figure.scale - held.radius;
    figure.hugFrom.set(x, height, y);
    figure.hugFlight = clamp(way / Math.max(speed, 1), 0.02, HUG_MAX_FLIGHT);
    figure.hugTime = 0;
    figure.caughtTimer = figure.hugFlight + HUG_SECONDS + HUG_RELEASE_TIME; // no hand goes back to the stick before
  } else if (figure.hugTime >= 0) {
    figure.hugTime += dt;
  }
  if (figure.hugTime < 0) return;
  // Thrown or lost: the hands open at once.
  if (!held) figure.hugTime = Math.max(figure.hugTime, figure.hugFlight + HUG_SECONDS);
  const sinceHit = figure.hugTime - figure.hugFlight;
  if (sinceHit >= HUG_SECONDS + HUG_RELEASE_TIME) {
    figure.hugTime = -1;
    return;
  }
  pose.hug = 1 - ramp(HUG_SECONDS, HUG_SECONDS + HUG_RELEASE_TIME, sinceHit);
  pose.hugHands = pose.hug * ramp(0, HUG_COVER_TIME, sinceHit);
  if (sinceHit > 0 && sinceHit < HUG_BOUNCE_TIME) pose.hugBounce = Math.sin(Math.PI * sinceHit / HUG_BOUNCE_TIME);
}

/** Point (torso space, into _hug) of the centre of a ball caught with the chest. */
function hugPoint(figure, held) {
  return _hug.set(0, HUG_Y, CHEST_FRONT - HUG_SQUASH + held.radius / figure.scale + HUG_BOUNCE * pose.hugBounce);
}

/** Moves the drawn ball to the chest: from where it was at the catch, and in the end to where it is carried. */
function placeHuggedBall(figure, held) {
  hugPoint(figure, held).applyMatrix4(figure.torso.matrixWorld);
  const flown = Math.min(1, figure.hugTime / figure.hugFlight);
  _target.copy(figure.hugFrom).lerp(_hug, flown);
  held.mesh.position.lerp(_target, pose.hug);
}

/** Moves the drawn ball out of the body, and figure.holdTarget (its centre in torso space) with it. */
function keepBallOutside(figure, held, frame, dt) {
  const target = figure.holdTarget;
  const room = held.radius / figure.scale + BALL_BODY_GAP;
  const width = BODY_HALF_WIDTH + room;
  const depth = BODY_HALF_DEPTH + room;
  // In units of the ellipse on which the ball's centre may be at the closest.
  const x = target.x / width;
  const z = target.z / depth;
  const inside = 1 - x * x - z * z;
  let shiftX = 0;
  let shiftZ = 0;
  if (inside > 0) {
    // To the side of the player it is held at. The lean does not count: it takes the chest past a ball at the centre.
    const yaw = figure.yaw + pose.twist;
    const dx = held.x - figure.root.position.x;
    const dz = held.y - figure.root.position.z;
    let dirX = (dx * Math.cos(yaw) - dz * Math.sin(yaw)) / width;
    let dirZ = (dx * Math.sin(yaw) + dz * Math.cos(yaw)) / depth;
    dirZ += BALL_FRONT_PULL * Math.max(0, 1 - Math.hypot(dirX, dirZ));
    const length = Math.hypot(dirX, dirZ);
    if (length > 1e-3) { dirX /= length; dirZ /= length; } else { dirX = 0; dirZ = 1; }
    const along = x * dirX + z * dirZ;
    const way = Math.sqrt(along * along + inside) - along; // until it is on the ellipse
    shiftX = way * dirX * width;
    shiftZ = way * dirZ * depth;
  }
  const blend = frame.restart ? 1 : 1 - Math.exp(-dt / BALL_SHIFT_TAU);
  figure.ballShiftX += (shiftX - figure.ballShiftX) * blend;
  figure.ballShiftZ += (shiftZ - figure.ballShiftZ) * blend;
  target.x += figure.ballShiftX;
  target.z += figure.ballShiftZ;
  held.mesh.position.copy(target).applyMatrix4(figure.torso.matrixWorld);
}

/** Advances the poses of the start of the game. frame.startCall: 1 after "Sticks down!", 2 after "Ready!", else 0. */
function updateStart(figure, frame, dt) {
  const call = frame.startCall || 0;
  figure.start = blendWeight(figure.start, call > 0, dt, START_DOWN_TIME, START_UP_TIME);
  figure.startCarrying = call === 0 || figure.startTime < START_DOWN_TIME;
  if (call > 0) {
    figure.startTime += dt;
    figure.startSet = blendWeight(figure.startSet, call === 2, dt, START_SET_TIME, START_SET_TIME);
  } else if (figure.start === 0) {
    figure.startTime = 0;
    figure.startSet = 0;
  }
}

/** Upper body at the start of the game; legs, stick and arms follow in poseLegs, poseStick and poseArms. */
function poseStart(figure, breathe) {
  pose.start = ramp(0, 1, figure.start);
  pose.startSet = ramp(0, 1, figure.startSet);
  pose.startRest = 0;
  if (pose.start === 0) return;
  // Bent down until the stick lies on the grass, then up again.
  const risen = ramp(START_DOWN_TIME, START_KNEEL_TIME, figure.startTime);
  const kneelLean = mix(START_LAY_LEAN, START_LEAN[0], risen);
  pose.startRest = risen * (1 - ramp(0, 0.6, figure.startSet));
  pose.leanX = mix(pose.leanX, mix(kneelLean, START_LEAN[1], pose.startSet) + 0.015 * breathe, pose.start);
  pose.leanZ *= 1 - pose.start;
  pose.twist = mix(pose.twist, -figure.stickSide * mix(START_TWIST[0], START_TWIST[1], pose.startSet), pose.start);
}

/** Moves the feet that poseLegs has placed to the start position. Returns the height of the hips. */
function placeStartFeet(figure, hipY) {
  const hipZ = mix(START_HIP_Z[0], START_HIP_Z[1], pose.startSet);
  let y = mix(hipY, mix(START_HIP_Y[0], START_HIP_Y[1], pose.startSet), pose.start);
  figure.hips.position.z = hipZ * pose.start;
  for (let i = 0; i < 2; i++) {
    const back = figure.legs[i].side === figure.stickSide;
    // One after the other: the front foot steps first, and the back foot leaves first.
    const w = back ? ramp(0.35, 1, figure.start) : ramp(0, 0.55, figure.start);
    const pitch = back ? mix(START_BACK_FOOT_PITCH[0], START_BACK_FOOT_PITCH[1], pose.startSet) : 0;
    const ankleY = SOLE * Math.cos(pitch) + TOE_Z * Math.sin(pitch);
    _footZ[i] = mix(_footZ[i], back ? START_BACK_FOOT_Z : START_FRONT_FOOT_Z, w) - figure.hips.position.z;
    _footX[i] = mix(_footX[i], START_FOOT_OUT, w);
    _footPitch[i] = mix(_footPitch[i], pitch, w);
    _ankleY[i] = mix(_ankleY[i], ankleY, w) + START_STEP_LIFT * Math.sin(Math.PI * w);
    y = Math.min(y, hipLimit(i));
  }
  return y;
}

/** Turns the upper body to the ball in both hands, and bends down to one on the grass. */
function poseBallHandling(figure, held) {
  const w = ramp(0, 1, figure.catching);
  if (w > 0) {
    const angle = wrapAngle(yawOf(figure.catchPoint.x - figure.root.position.x, figure.catchPoint.z - figure.root.position.z) - figure.yaw);
    const low = w * ramp(0.9, 0.3, figure.catchPoint.y);
    pose.twist += 0.6 * clamp(angle, -1, 1) * w;
    pose.leanX += 0.65 * low;
    pose.squat += 0.55 * low;
  }
  if (held && figure.twoHands > 0) {
    const angle = wrapAngle(yawOf(held.x - figure.root.position.x, held.y - figure.root.position.z) - figure.yaw);
    // a hit turns the chest to the ball at once
    pose.twist += clamp(angle, -1, 1) * Math.max(ramp(0, 1, figure.twoHands), pose.hug * Math.min(1, figure.hugTime / 0.08));
  }
  // Knocked back a little by the hit, then bent over the ball.
  pose.leanX += 0.2 * pose.hugHands - 0.16 * pose.hugBounce;
  pose.squat += 0.1 * pose.hugHands + 0.1 * pose.hugBounce;
}

function poseTackler(figure) {
  const w = ramp(0, 1, figure.tackling);
  const partner = figure.partner;
  if (w === 0 || !partner) return;
  const dx = partner.root.position.x - figure.root.position.x;
  const dz = partner.root.position.z - figure.root.position.z;
  const dist = Math.max(0.01, Math.sqrt(dx * dx + dz * dz));
  const lunge = clamp(dist - WRAP_BODY_GAP, 0, MAX_LUNGE);
  pose.squat += 0.62 * w;
  pose.wide += 0.4 * w;
  pose.leanX += 0.5 * w;
  pose.leanZ += 0.3 * w; // head goes past the partner's side, not into the chest
  pose.split += 0.28 * w;
  pose.offX += w * (dx / dist * lunge - dz / dist * 0.1);
  pose.offZ += w * (dz / dist * lunge + dx / dist * 0.1);
  pose.wrap = w;
}

function poseTackled(figure) {
  const w = ramp(0, 1, figure.tackled);
  if (w === 0) return;
  // Pushed away from the tackler, given in the figure's own frame.
  let ax = 0;
  let az = -1;
  const sin = Math.sin(figure.yaw);
  const cos = Math.cos(figure.yaw);
  if (figure.partner) {
    const dx = figure.root.position.x - figure.partner.root.position.x;
    const dz = figure.root.position.z - figure.partner.root.position.z;
    const dist = Math.max(0.01, Math.sqrt(dx * dx + dz * dz));
    ax = (dx * cos - dz * sin) / dist;
    az = (dx * sin + dz * cos) / dist;
  }
  const sway = 0.2 + 0.08 * Math.sin(figure.idle * 9);
  pose.squat += 0.42 * w;
  pose.wide += 0.6 * w;
  pose.leanX += (sway * az + 0.05) * w;
  pose.leanZ += (-sway * ax + 0.05 * Math.sin(figure.idle * 6.3)) * w;
  pose.split += 0.18 * w;
  const push = (0.05 + 0.03 * Math.sin(figure.idle * 9)) * w;
  pose.offX += (ax * cos + az * sin) * push;
  pose.offZ += (-ax * sin + az * cos) * push;
}

function poseAttempt(figure) {
  if (!figure.attempt) return;
  const side = figure.attemptSide;
  const dx = figure.runnerX - figure.root.position.x;
  const dz = figure.runnerZ - figure.root.position.z;
  const dist = Math.max(0.01, Math.sqrt(dx * dx + dz * dz));
  const fx = dx / dist;
  const fz = dz / dist;
  // Aim the body past the runner's side: it must not go through them, and the arm has a free way round.
  const ahead = clamp(dist - GRAB_SHORT, 0, MAX_LUNGE);
  const beside = (figure.attempt === 1 ? STAND_GRAB_BESIDE : JUMP_GRAB_BESIDE) * side;
  let body;
  if (figure.attempt === 1) {
    const u = figure.attemptTime / STAND_GRAB_TIME;
    body = ramp(0, 0.45, u) * (1 - ramp(0.62, 1, u));
    pose.past = ramp(0, 0.35, u) * (1 - ramp(0.7, 1, u)); // sideways first, and back last
    pose.squat += 0.6 * body;
    pose.leanX += 0.95 * body;
    pose.split += 0.3 * body;
    pose.grab = ramp(0, 0.2, u) * (1 - ramp(0.7, 1, u));
    pose.reach = ramp(0.08, 0.5, u) * (1 - 0.7 * ramp(0.64, 1, u));
  } else {
    const u = figure.attemptTime / JUMP_GRAB_TIME;
    body = ramp(0.06, 0.5, u) * (1 - ramp(0.72, 1, u));
    pose.past = ramp(0, 0.38, u) * (1 - ramp(0.78, 1, u));
    const flight = clamp((u - 0.12) / 0.58, 0, 1);
    pose.hop = JUMP_HEIGHT * 4 * flight * (1 - flight);
    pose.air = ramp(0.1, 0.28, u) * (1 - ramp(0.58, 0.72, u));
    pose.pitch = 0.95 * ramp(0.1, 0.45, u) * (1 - ramp(0.7, 0.97, u));
    // Dip for the take-off, deep landing.
    pose.squat += 0.5 * ramp(0, 0.1, u) * (1 - ramp(0.1, 0.24, u))
      + 1.0 * ramp(0.4, 0.66, u) * (1 - ramp(0.74, 1, u));
    pose.leanX += 0.35 * body;
    pose.split += 0.2 * ramp(0.6, 0.74, u) * (1 - ramp(0.8, 1, u));
    pose.grab = ramp(0.04, 0.25, u) * (1 - ramp(0.76, 1, u));
    pose.reach = ramp(0.12, 0.58, u) * (1 - 0.7 * ramp(0.7, 1, u));
  }
  pose.splitSide = side;
  pose.twist += 0.5 * side * body; // grabbing shoulder forward
  pose.offX += body * fx * ahead + pose.past * fz * beside;
  pose.offZ += body * fz * ahead - pose.past * fx * beside;
}

/** The flag runner's body gives way to the side on which the seeker does not come past. */
function poseEvade(figure, seeker, dt) {
  let wanted = 0; // signed: toward the seeker's attemptSide
  if (seeker && seeker.attempt) {
    const u = seeker.attemptTime / (seeker.attempt === 2 ? JUMP_GRAB_TIME : STAND_GRAB_TIME);
    wanted = seeker.attemptSide * figure.close * ramp(0, 0.4, u) * (1 - ramp(0.65, 1, u));
  }
  // Eased, as the other seeker may become the closest one at any time.
  figure.evade += (wanted - figure.evade) * (1 - Math.exp(-dt / EVADE_TAU));
  // Facing the seeker, the runner's left is the seeker's right.
  pose.offX += figure.evade * EVADE_SHIFT * Math.cos(figure.yaw);
  pose.offZ -= figure.evade * EVADE_SHIFT * Math.sin(figure.yaw);
  pose.leanZ -= 0.15 * figure.evade;
  pose.evade = Math.abs(figure.evade);
  pose.evadeSide = figure.evade > 0 ? -1 : 1;
}

/** How far (0..1) the flag runner's hand on this side (1 left, -1 right) is drawn back between two shoves. */
function drawnBack(figure, side) {
  return 0.5 + 0.5 * Math.sin(figure.idle * PUSH_RATE + (side > 0 ? 0 : Math.PI));
}

/** Whether `seeker` is close enough to the flag runner `figure` to be kept off, and not behind them. */
function isPushable(figure, seeker) {
  if (!seeker) return false;
  const dx = seeker.root.position.x - figure.root.position.x;
  const dz = seeker.root.position.z - figure.root.position.z;
  return dx * dx + dz * dz < PUSH_FAR * PUSH_FAR && dx * Math.sin(figure.yaw) + dz * Math.cos(figure.yaw) > 0;
}

const _shoulders = [new THREE.Vector3(), new THREE.Vector3()];

/**
 * The flag runner's hands go to the shoulders of the seeker in front; with the other seeker there too,
 * each arm keeps off the one on its side. The arm at the back does nothing. Needs _toTorso.
 */
function updatePush(figure, ctx, dt) {
  const first = ctx && isPushable(figure, ctx.seeker) ? ctx.seeker : null;
  const second = first && figure.backArm === 0 && isPushable(figure, ctx.otherSeeker) ? ctx.otherSeeker : null;
  let secondSide = 0;
  if (second) {
    const cos = Math.cos(figure.yaw);
    const sin = Math.sin(figure.yaw);
    const across = (seeker) => (seeker.root.position.x - figure.root.position.x) * cos - (seeker.root.position.z - figure.root.position.z) * sin;
    secondSide = across(second) > across(first) ? 1 : -1;
  }
  const blend = 1 - Math.exp(-dt / PUSH_TAU);
  for (const arm of figure.arms) {
    const seeker = arm.side === BACK_ARM_SIDE && figure.backArm > 0 ? null : (arm.side === secondSide ? second : first);
    let wanted = 0;
    if (seeker) {
      seeker.torso.updateWorldMatrix(true, false);
      for (let i = 0; i < 2; i++) {
        _shoulders[i].set(i === 0 ? SHOULDER_X : -SHOULDER_X, SHOULDER_Y - 0.03, 0.05).applyMatrix4(seeker.torso.matrixWorld).applyMatrix4(_toTorso);
      }
      // Both hands on one seeker: each to the shoulder on its side; a single hand to the nearer one.
      const [a, b] = _shoulders;
      const own = SHOULDER_X * arm.side;
      const isPair = !second && figure.backArm === 0;
      const takesA = isPair ? (a.x - b.x) * arm.side > 0 : Math.abs(a.x - own) + Math.abs(a.z) < Math.abs(b.x - own) + Math.abs(b.z);
      const at = takesA ? a : b;
      const dist = Math.sqrt(distanceSq(figure, seeker));
      wanted = ramp(PUSH_FAR, PUSH_NEAR, dist);
      if (arm.push < 0.02) arm.pushAt.copy(at);
      else arm.pushAt.lerp(at, blend);
    }
    arm.push += (wanted - arm.push) * blend;
    if (arm.push < 0.001) arm.push = 0;
  }
}

// Spheres that stand for a body without its arms: [part, height in it (m), radius (m)], before scaling.
const BODY_SPHERES = [
  ['hips', 0, 0.17], ['torso', 0.17, 0.18], ['torso', 0.31, 0.19], ['torso', 0.45, 0.18], ['head', 0.04, 0.17],
  ['thigh', -0.22, 0.1], ['thigh', -0.4, 0.1], ['shin', -0.2, 0.08],
];

function createBodySpheres() {
  const spheres = [];
  for (const [part, y, radius] of BODY_SPHERES) {
    for (let i = 0; i < (part === 'thigh' || part === 'shin' ? 2 : 1); i++) {
      spheres.push({ part: part, y: y, size: radius, radius: radius, leg: i, at: new THREE.Vector3() });
    }
  }
  return spheres;
}

const _seekerSpheres = createBodySpheres();

/** Puts the spheres (createBodySpheres) where the posed figure's body is, in the world. */
function placeBodySpheres(figure, spheres) {
  figure.hips.updateWorldMatrix(true, false);
  figure.torso.updateWorldMatrix(false, false);
  figure.head.updateWorldMatrix(false, false);
  for (const leg of figure.legs) {
    leg.hip.updateWorldMatrix(false, false);
    leg.knee.updateWorldMatrix(false, false);
  }
  for (const sphere of spheres) {
    const leg = figure.legs[sphere.leg];
    const node = sphere.part === 'thigh' ? leg.hip : (sphere.part === 'shin' ? leg.knee : figure[sphere.part]);
    sphere.radius = sphere.size * figure.scale;
    sphere.at.set(0, sphere.y, 0).applyMatrix4(node.matrixWorld);
  }
}

/**
 * Moves a seeker's posed body off the flag runner's where they would be inside each other: back,
 * or sideways while it goes past. `runnerSpheres`: the runner's body, null without a runner nearby.
 */
function separateFromRunner(figure, runnerSpheres, dt) {
  let wanted = 0;
  const dx = figure.root.position.x - figure.runnerX;
  const dz = figure.root.position.z - figure.runnerZ;
  const dist = Math.max(0.01, Math.sqrt(dx * dx + dz * dz));
  const side = pose.past * figure.attemptSide;
  let ux = (1 - pose.past) * dx / dist - side * dz / dist;
  let uz = (1 - pose.past) * dz / dist + side * dx / dist;
  const length = Math.max(0.01, Math.sqrt(ux * ux + uz * uz));
  ux /= length;
  uz /= length;
  if (runnerSpheres) {
    placeBodySpheres(figure, _seekerSpheres);
    for (const a of _seekerSpheres) {
      for (const b of runnerSpheres) {
        const reach = a.radius + b.radius;
        const gap = reach * reach - a.at.distanceToSquared(b.at);
        if (gap <= 0) continue;
        // Way along (ux, uz) until the two spheres only touch.
        const along = (a.at.x - b.at.x) * ux + (a.at.z - b.at.z) * uz;
        wanted = Math.max(wanted, Math.sqrt(along * along + gap) - along);
      }
    }
  }
  wanted = Math.min(wanted, MAX_SEPARATION);
  const step = (wanted - figure.separation) * (1 - Math.exp(-dt / SEPARATION_TAU));
  figure.separation += clamp(step, -SEPARATION_SPEED * dt, SEPARATION_SPEED * dt);
  figure.body.position.x += ux * figure.separation;
  figure.body.position.z += uz * figure.separation;
}

/** Hand target (world) of a catch attempt: from the chest round the runner's side to the flag. */
function setGrabTarget(figure) {
  const side = figure.attemptSide;
  const x = figure.root.position.x;
  const z = figure.root.position.z;
  const dx = figure.runnerX - x;
  const dz = figure.runnerZ - z;
  const dist = Math.max(0.01, Math.sqrt(dx * dx + dz * dz));
  const fx = dx / dist;
  const fz = dz / dist;
  const t = pose.reach;
  const a = (1 - t) * (1 - t);
  const b = 2 * t * (1 - t);
  const c = t * t;
  _target.set(
    a * (x + fx * 0.4 + fz * side * 0.3) + b * (figure.runnerX + fz * side * GRAB_WAY_BESIDE) + c * figure.flagX,
    a * 1.1 + b * (figure.flagY + 0.35) + c * figure.flagY,
    a * (z + fz * 0.4 - fx * side * 0.3) + b * (figure.runnerZ - fx * side * GRAB_WAY_BESIDE) + c * figure.flagZ
  );
}

/** How far (0..1) the left (0) or right (1) foot is through its cycle; it touches down at 0. */
function footCycle(phase, i) {
  const turns = phase / (Math.PI * 2) + (i === 0 ? -0.25 : 0.25);
  return turns - Math.floor(turns);
}

function mix(a, b, t) {
  return a + (b - a) * t;
}

/** Highest hips (m) at which the leg still reaches the foot that poseLegs has placed. */
function hipLimit(i) {
  const legLen = THIGH_LEN + SHIN_LEN - 0.005;
  const flat = _footZ[i] * _footZ[i] + _footX[i] * _footX[i];
  return _ankleY[i] + Math.sqrt(Math.max(0.04, legLen * legLen - flat));
}

/**
 * Poses hips and legs for moving at `speed` (m/s real) in the direction (moveF forward, moveS
 * to the left), walking or running (pose.runs). Returns the metres covered per cycle, which
 * set the cadence: with them planted feet stand still on the grass.
 */
function poseLegs(figure, speed, moveF, moveS, squat) {
  const stepping = Math.min(1, speed / STRIDE_RAMP_SPEED);
  const run = Math.min(1, speed / RUN_FULL_SPEED);
  const runs = pose.runs;
  const fast = clamp((speed - RUN_ON_SPEED) / (SPRINT_SPEED - RUN_ON_SPEED), 0, 1);
  const duty = mix(0.5, mix(RUN_DUTY[0], RUN_DUTY[1], fast), runs);
  // Where a foot lands and leaves the grass, m in front of the hip along the movement.
  const half = Math.min(MAX_HALF_STRIDE, 0.2 + 0.08 * speed) * stepping * (1 - 0.3 * squat);
  const stance = mix(RUN_STANCE[0], RUN_STANCE[1], fast) * (1 - 0.3 * squat);
  const land = mix(half, RUN_LAND_AHEAD * stance, runs);
  const leave = mix(-half, (RUN_LAND_AHEAD - 1) * stance, runs);
  const heelLift = mix(RUN_HEEL_LIFT[0], RUN_HEEL_LIFT[1], fast) * (1 - 0.5 * squat);
  // Side steps are shorter.
  const sideScale = Math.min(1, MAX_SIDE_STEP * stepping / Math.max(half, 1e-3)) * moveS;

  const lift = 0.22 * stepping * (0.4 + 0.6 * run) * (1 - 0.5 * squat) * (1 - 0.45 * Math.abs(moveS));
  const out = 0.02 + 0.16 * Math.abs(moveS) * stepping * (1 - pose.wide) + 0.22 * pose.wide;
  // Running: highest between two steps, lowest over the planted foot.
  const bounce = RUN_BOUNCE * Math.cos(4 * Math.PI * (footCycle(figure.phase, 0) - (duty + 0.5) / 2)) - RUN_HIP_DROP;
  let hipY = HIP_Y - SQUAT_DROP * squat + pose.hop
    + (1 - squat) * (runs * bounce - (1 - runs) * WALK_HIP_DROP * stepping);

  // The legs swing along the movement, whichever way the body looks: a foot is in the air
  // while it travels with the movement and planted while it travels against it.
  for (let i = 0; i < 2; i++) {
    const side = figure.legs[i].side;
    const cycle = footCycle(figure.phase, i);
    let travel; // m in front of the hip along the movement
    let up = 0; // walking: 0..1
    let runLift = 0; // m
    let runPitch;
    if (cycle < duty) {
      // Planted, the foot travels back at a constant speed: that of the grass under the figure.
      const t = cycle / duty;
      travel = mix(land, leave, t);
      runPitch = 0.85 * ramp(0.4, 1, t);
    } else {
      const t = (cycle - duty) / (1 - duty);
      const walkTravel = mix(leave, land, 0.5 - 0.5 * Math.cos(Math.PI * t));
      up = Math.sin(Math.PI * t);
      // Running, the foot leaves and lands with some of the speed of the grass: it trails behind
      // for a moment, and reaches further out than where it lands.
      const pull = -0.5 * (land - leave) / duty * (1 - duty);
      const runTravel = mix(leave, land, t * t * (3 - 2 * t)) + pull * t * (1 - t) * (1 - 2 * t);
      travel = mix(walkTravel, runTravel, runs);
      runLift = heelLift * ramp(0, 0.4, t) * (1 - ramp(0.4, 1, t));
      runPitch = mix(0.85, 1.35, ramp(0, 0.35, t)) * (1 - ramp(0.35, 0.95, t));
    }
    let footZ = travel * moveF - 0.1 * up * stepping * moveF * (1 - runs);
    const walkPitch = run * (1 - 0.7 * squat) * (0.9 * up - (footZ < 0 ? 1.1 : 0.5) * footZ);
    const pitch = mix(walkPitch, runPitch, runs) + 1.1 * pose.air;
    footZ += (side === pose.splitSide ? 1 : -1) * pose.split * (1 - pose.air) - 0.5 * pose.air;
    // Ankle height at which toe or heel just touches the grass.
    const sinP = Math.sin(pitch);
    const sole = SOLE * Math.cos(pitch) + (sinP > 0 ? TOE_Z : -HEEL_Z) * sinP;
    _footZ[i] = footZ;
    _footX[i] = out + side * sideScale * travel;
    _footPitch[i] = pitch;
    _ankleY[i] = sole + mix(lift * up, runLift, runs) + pose.hop + 0.2 * pose.air;
    // A long step brings the hips down instead of lifting the foot off the grass.
    hipY = Math.min(hipY, hipLimit(i));
  }
  figure.hips.position.z = 0;
  if (pose.start > 0) hipY = placeStartFeet(figure, hipY);
  figure.hips.position.y = hipY;
  figure.hips.rotation.x = pose.pitch;
  for (let i = 0; i < 2; i++) {
    poseLeg(figure.legs[i], _footX[i], _ankleY[i], _footZ[i], hipY, pose.pitch, _footPitch[i]);
  }
  return (land - leave) * Math.sqrt(moveF * moveF + sideScale * sideScale) / duty;
}

/** Moves the hands' weights between stick and ball. `reaching`: both are on their way to a ball. */
function updateGrips(figure, held, reaching, dt) {
  if (figure.attempt) figure.stickSide = figure.attemptSide;
  else if (held) figure.stickSide = -figure.holdSide;
  // A seeker reaches for the flag with one hand only, at any speed.
  const busy = figure.tackling > 0 || reaching || (held && figure.caughtTimer > 0);
  const onStick = !figure.isFlagRunner && !busy && (figure.riding || figure.attempt > 0 || figure.start > 0);
  const both = !!held && !onStick;
  figure.twoHands = blendWeight(figure.twoHands, both, dt, GRIP_TIME, GRIP_TIME);
  for (let i = 0; i < 2; i++) {
    const arm = figure.arms[i];
    arm.grip = blendWeight(arm.grip, onStick && arm.side === figure.stickSide, dt, GRIP_TIME, GRIP_TIME);
    arm.hold = blendWeight(arm.hold, !!held && (both || arm.side === figure.holdSide), dt, HOLD_BLEND_TIME, HOLD_BLEND_TIME);
  }
}

/** Point of the stick (torso space, into _grip) where a hand holds it. */
function gripPoint(tilt, yaw) {
  const flat = STICK_GRIP * Math.cos(tilt);
  return _grip.set(flat * Math.sin(yaw), STICK_Y + STICK_GRIP * Math.sin(tilt), flat * Math.cos(yaw)).applyQuaternion(_qTorso);
}

/** Lays the stick between the thighs, up into the hand or (start of the game) on the grass; leaves the hand's place in _grip. */
function poseStick(figure) {
  const left = ramp(0, 1, figure.arms[0].grip);
  const right = ramp(0, 1, figure.arms[1].grip);
  const side = left >= right ? 1 : -1;
  let yaw = STICK_YAW * (left - right);
  _qTorso.copy(figure.torso.quaternion).invert();
  let tilt = STICK_TILT;
  for (let i = 0; i < 3; i++) {
    gripPoint(tilt, side * STICK_YAW);
    const missing = Math.hypot(_grip.x - side * SHOULDER_X, _grip.y - SHOULDER_Y, _grip.z) - ARM_REACH;
    if (missing <= 0) break;
    tilt = Math.min(0.9, tilt + 4 * missing);
  }
  tilt = STICK_REST_TILT + (tilt - STICK_REST_TILT) * Math.max(left, right);
  const lying = pose.start;
  tilt *= 1 - lying;
  yaw = mix(yaw, figure.stickSide * START_STICK_YAW, lying);
  figure.stick.position.set(0, mix(STICK_Y, STICK_RADIUS - figure.hips.position.y, lying),
    (START_STICK_Z - figure.hips.position.z) * lying);
  figure.stick.rotation.set(-tilt, yaw, 0);
  gripPoint(tilt, yaw);
  if (lying > 0) {
    _target.copy(figure.stick.position);
    _target.y += START_HAND_UP * lying - STICK_Y; // STICK_Y is in _grip already
    _grip.add(_target.applyQuaternion(_qTorso));
    if (figure.startCarrying) {
      // Not further down than the hand gets.
      _target.set(figure.stickSide * SHOULDER_X, SHOULDER_Y, 0).sub(_grip).applyQuaternion(figure.torso.quaternion);
      const down = Math.sqrt(Math.max(0, START_CARRY_REACH ** 2 - _target.x ** 2 - _target.z ** 2));
      const raise = Math.max(0, _target.y - down) * (1 - pose.startRest);
      figure.stick.position.y += raise;
      _grip.add(_target.set(0, raise, 0).applyQuaternion(_qTorso));
    }
  }
}

/**
 * Arms: running swing, blended over by a hand at the stick, guard, keeping seekers off, an arm at the
 * back, wrap, grab, catching and holding a ball (`held`: its position, or null).
 */
function poseArms(figure, held, reaching, run, moveF, ctx, frame, dt) {
  const s = Math.sin(figure.phase);
  const still = 1 - run;
  const breathe = Math.sin(figure.idle * 2.2);
  // World targets need the torso's inverse; most figures just swing their arms.
  if (pose.wrap > 0 || pose.grab > 0 || figure.catching > 0 || held || figure.isFlagRunner) {
    figure.torso.updateWorldMatrix(true, false);
    _toTorso.copy(figure.torso.matrixWorld).invert();
  }
  if (held) {
    figure.holdTarget.set(held.x, held.height, held.y).applyMatrix4(_toTorso);
    keepBallOutside(figure, held, frame, dt);
    if (!figure.holdValid || Math.abs(figure.holdTarget.x) > 0.12) figure.holdSide = figure.holdTarget.x >= 0 ? 1 : -1;
    figure.holdValid = true;
    if (pose.hug > 0) placeHuggedBall(figure, held);
    held.shift.set(held.mesh.position.x - held.x, held.mesh.position.y - held.height, held.mesh.position.z - held.y);
  } else {
    figure.ballShiftX = figure.ballShiftZ = 0;
  }
  updateGrips(figure, held, reaching, dt);
  if (figure.isFlagRunner) updatePush(figure, ctx, dt);
  else poseStick(figure);

  let backX = 0;
  let backY = 0;
  let backZ = 0;
  let acrossX = 0;
  let acrossZ = 0;
  if (pose.wrap > 0) {
    // Point behind the partner's back, seen from this tackler.
    const partner = figure.partner;
    partner.torso.updateWorldMatrix(true, false);
    _target.set(0, 0.24, 0).applyMatrix4(partner.torso.matrixWorld);
    const dx = partner.root.position.x - figure.root.position.x;
    const dz = partner.root.position.z - figure.root.position.z;
    const dist = Math.max(0.01, Math.sqrt(dx * dx + dz * dz));
    backX = _target.x + dx / dist * WRAP_BACK;
    backY = _target.y;
    backZ = _target.z + dz / dist * WRAP_BACK;
    acrossX = dz / dist * 0.05;
    acrossZ = -dx / dist * 0.05;
  }

  for (let i = 0; i < 2; i++) {
    const arm = figure.arms[i];
    const side = arm.side;
    const sign = i === 0 ? 1 : -1; // left arm swings back while the left leg is forward
    _euler.set((0.7 + 0.25 * pose.runs) * run * moveF * s * sign + 0.15 * pose.runs, 0, side * (0.12 + 0.03 * breathe * still));
    arm.shoulder.quaternion.setFromEuler(_euler);
    let elbow = 0.2 + 1.0 * run + 0.15 * run * Math.max(0, -s * sign);
    elbow = mix(elbow, 1.6 - 0.3 * s * sign, pose.runs);
    const grip = ramp(0, 1, arm.grip);
    if (pose.ready > 0) {
      // Hands in front of the belly, ready for a ball.
      _target.set(side * 0.17, 0.2 + 0.015 * breathe, 0.36);
      const bend = solveReach(arm, _target, 0, 1, -1, -0.4);
      arm.shoulder.quaternion.slerp(_qIk, pose.ready);
      elbow += (bend - elbow) * pose.ready;
    }
    if (pose.guard > 0) {
      // Hands low in front, ready to fend off or to grab.
      const tuck = side === pose.evadeSide ? pose.evade : 0;
      _target.set(side * (0.36 - 0.2 * tuck), 0.2 + 0.04 * Math.sin(figure.idle * 5 + i * 2), 0.42 - 0.08 * figure.close);
      const bend = solveReach(arm, _target, 0, 1, -0.6, -0.4);
      arm.shoulder.quaternion.slerp(_qIk, pose.guard);
      elbow += (bend - elbow) * pose.guard;
    }
    if (arm.push > 0) {
      const bend = solveReach(arm, arm.pushAt, PUSH_GAP + PUSH_BACK * drawnBack(figure, side), 0.8, -1, -0.2);
      arm.shoulder.quaternion.slerp(_qIk, arm.push);
      elbow += (bend - elbow) * arm.push;
    }
    if (figure.backArm > 0 && side === BACK_ARM_SIDE) {
      const weight = ramp(0, 1, figure.backArm);
      _target.set(side * 0.04, 0.16, -0.21); // the small of the back, above the flag
      const bend = solveReach(arm, _target, 0, 1, -0.2, -0.9);
      arm.shoulder.quaternion.slerp(_qIk, weight);
      elbow += (bend - elbow) * weight;
    }
    if (grip > 0) {
      const bend = solveReach(arm, _grip, 0, 1, -0.2, -0.7);
      arm.shoulder.quaternion.slerp(_qIk, grip);
      elbow += (bend - elbow) * grip;
    }
    if (pose.start > 0) {
      // Kneeling, the hands rest on the front knee: the free one at once, the other one after laying down the stick.
      const free = side !== figure.stickSide;
      const rest = free ? pose.start * (1 - pose.startSet) : pose.start * pose.startRest;
      const set = free ? pose.start * pose.startSet : 0;
      if (set > 0) {
        _euler.set(START_ARM_BACK, 0, side * 0.15);
        arm.shoulder.quaternion.slerp(_qIk.setFromEuler(_euler), set);
        elbow += (START_ARM_BEND - elbow) * set;
      }
      if (rest > 0) {
        _target.set(-figure.stickSide * (free ? 0.16 : 0.08), START_HIP_Y[0] + 0.13, free ? 0.32 : 0.38)
          .sub(figure.hips.position).applyQuaternion(_qTorso);
        const bend = solveReach(arm, _target, 0, 1, -0.6, -0.4);
        arm.shoulder.quaternion.slerp(_qIk, rest);
        elbow += (bend - elbow) * rest;
      }
    }
    if (pose.wrap > 0) {
      _target.set(backX + side * acrossX, backY + side * 0.03, backZ + side * acrossZ).applyMatrix4(_toTorso);
      const bend = solveReach(arm, _target, 0, 1, 0.1, 0);
      arm.shoulder.quaternion.slerp(_qIk, pose.wrap);
      elbow += (bend - elbow) * pose.wrap;
    }
    if (pose.grab > 0) {
      let bend;
      let weight = pose.grab;
      if (side === -figure.attemptSide) { // the arm next to the runner
        setGrabTarget(figure);
        _target.applyMatrix4(_toTorso);
        bend = solveReach(arm, _target, 0, 1, 0.5, 0);
      } else {
        // The other hand is at the stick; until it is there it goes out and back for balance.
        weight *= 1 - grip;
        _target.set(side * 0.6, 0.3, -0.05);
        bend = solveReach(arm, _target, 0, 0.3, -1, -0.5);
      }
      arm.shoulder.quaternion.slerp(_qIk, weight);
      elbow += (bend - elbow) * weight;
    }
    if (figure.catching > 0) {
      const weight = ramp(0, 1, figure.catching);
      _target.copy(figure.catchPoint).applyMatrix4(_toTorso);
      // Hands wait in front of the body: arms do not bend backwards.
      _target.set(clamp(_target.x, -0.45, 0.45) + side * HANDS_APART, clamp(_target.y, -0.4, 0.9), Math.max(0.25, _target.z));
      const bend = solveReach(arm, _target, 0, 1, -0.6, -0.3);
      arm.shoulder.quaternion.slerp(_qIk, weight);
      elbow += (bend - elbow) * weight;
    }
    if (arm.hold > 0 && figure.holdValid) {
      // Elbow outward, down and a little back. One hand under the ball's near side, two at its sides.
      const holdT = ramp(0, 1, arm.hold) * (1 - pose.hug);
      const both = ramp(0, 1, figure.twoHands);
      _target.copy(figure.holdTarget);
      _target.x += side * HANDS_APART * both;
      const bend = solveReach(arm, _target, BALL_REACH_GAP * (1 - both), 0.7, -1, -0.3);
      arm.shoulder.quaternion.slerp(_qIk, holdT);
      elbow += (bend - elbow) * holdT;
    }
    if (pose.hugHands > 0 && held) {
      // Over the front of the ball from both sides, one hand a little higher than the other.
      const r = held.radius / figure.scale + 0.035;
      hugPoint(figure, held);
      _target.set(side * 0.4 * r, _hug.y + side * 0.3 * r, _hug.z + 0.87 * r);
      const bend = solveReach(arm, _target, 0, 1, -0.5, 0.1);
      arm.shoulder.quaternion.slerp(_qIk, pose.hugHands);
      elbow += (bend - elbow) * pose.hugHands;
    }
    arm.elbow.rotation.x = -elbow;
  }
  if (figure.arms[0].hold === 0 && figure.arms[1].hold === 0) figure.holdValid = false;
}

/** The ring of the steered player and the immunity shield (ground ring, dome, icon). */
function updateMarkers(figure, player, frame, dt) {
  const colors = frame.colors;
  const selected = player.id !== undefined && player.id === frame.localPlayerId;
  figure.selectRing.visible = selected;
  if (selected && figure.selectRing.userData.colour !== colors.selectedPlayer) {
    figure.selectRing.userData.colour = colors.selectedPlayer;
    selectMaterial.color.set(colors.selectedPlayer);
  }
  figure.shield = blendWeight(figure.shield, !!player.dodgeball_immunity, dt, SHIELD_POP_TIME, SHIELD_POP_TIME);
  const shown = figure.shield > 0;
  // Seen from inside the head, head, neck, dome and icon would only be in the way.
  const inside = player.id !== undefined && player.id === frame.viewerId;
  figure.head.visible = !inside;
  figure.neck.visible = !inside;
  figure.immuneRing.visible = shown;
  figure.dome.visible = shown && !inside;
  figure.icon.visible = shown && !inside;
  if (!shown) return;
  updateShieldLook(colors.immunityShield, frame.nowMs || 0);
  const pop = Math.max(0.01, ramp(0, 1, figure.shield));
  figure.immuneRing.scale.set(pop, pop, 1);
  figure.dome.scale.set(0.8 * pop, 1.05 * pop * figure.scale, 0.8 * pop);
  figure.icon.scale.set(SHIELD_ICON_WIDTH * pop, SHIELD_ICON_HEIGHT * pop, 1);
}

/**
 * Poses one figure from a player (or the flag runner) for this frame. ctx (optional):
 * { runner, seeker (the closest one), otherSeeker: figures or null, flag: world position of the runner's flag, runnerSpheres: the
 * runner's body (placeBodySpheres), balls: of the game state }.
 */
export function updateFigure(figure, player, frame, isFlagRunner, ctx) {
  const dt = frame.dt || 0;
  const timeRatio = frame.timeRatio || 1;
  applyLook(figure, player, frame, !!isFlagRunner);

  const pos = player.position || player.pos || player;
  figure.root.position.set(pos.x, 0, pos.y);
  if (!figure.headingSet) {
    // toward the opponents' half, at the starting sideline into the pitch
    figure.yaw = frame.liningUp ? 0 : (pos.x < Config.PITCH_LENGTH / 2 ? Math.PI / 2 : -Math.PI / 2);
    figure.headingSet = true;
    if (frame.startCall && !isFlagRunner) { // seen for the first time after the call: down already
      figure.start = 1;
      figure.startTime = START_KNEEL_TIME;
      figure.startSet = frame.startCall === 2 ? 1 : 0;
    }
  }
  figure.idle = (figure.idle + dt) % 1000;

  const isSeeker = !isFlagRunner && roleName(player) === 'seeker';
  updateTackleState(figure, player, dt);
  if (!isFlagRunner && !isSeeker) updateStart(figure, frame, dt);
  if (isSeeker) updateAttempt(figure, player, ctx, dt, frame.grab);
  const held = frame.held && player.id !== undefined ? frame.held.get(player.id) || null : null;
  const reaching = !isFlagRunner && updateCatch(figure, player, held, ctx, frame, dt, timeRatio);
  updateHug(figure, held, frame, dt);
  updateHeading(figure, player, held, frame, ctx, dt, timeRatio);
  const sinYaw = Math.sin(figure.yaw);
  const cosYaw = Math.cos(figure.yaw);

  // Closeness of the flag duel.
  let near = 0;
  let close = 0;
  if (isFlagRunner && ctx && ctx.seeker) {
    const dx = ctx.seeker.root.position.x - pos.x;
    const dz = ctx.seeker.root.position.z - pos.y;
    const dist = Math.sqrt(dx * dx + dz * dz);
    near = ramp(RUNNER_SQUAT_FAR, RUNNER_SQUAT_NEAR, dist);
    close = ramp(DUEL_CLOSE_FAR, DUEL_CLOSE_NEAR, dist);
  } else if (isSeeker && figure.runnerDist >= 0 && !player.is_knocked_out) {
    near = ramp(SEEKER_READY_FAR, SEEKER_READY_NEAR, figure.runnerDist);
    close = ramp(DUEL_CLOSE_FAR, DUEL_CLOSE_NEAR, figure.runnerDist);
  }
  figure.near += (near - figure.near) * (1 - Math.exp(-6 * dt));
  figure.close += (close - figure.close) * (1 - Math.exp(-8 * dt));

  // Movement as it is drawn, so that the feet do not slide; smoothed as a vector, so a change
  // of direction passes through a short step instead of a jump of the legs.
  const vel = player.drawn_velocity || player.velocity || player.vel;
  const blend = 1 - Math.exp(-dt / GAIT_TAU);
  figure.gaitX += ((vel ? vel.x * timeRatio : 0) - figure.gaitX) * blend;
  figure.gaitY += ((vel ? vel.y * timeRatio : 0) - figure.gaitY) * blend;
  const speed = Math.sqrt(figure.gaitX * figure.gaitX + figure.gaitY * figure.gaitY);
  figure.riding = speed > (figure.riding ? REST_SPEED : RIDE_SPEED);
  const run = Math.min(1, speed / RUN_FULL_SPEED);
  const inv = 1 / Math.max(speed, 1e-3);
  const moveF = (figure.gaitX * sinYaw + figure.gaitY * cosYaw) * inv; // forward +, backward -
  const moveS = (figure.gaitX * cosYaw - figure.gaitY * sinYaw) * inv; // toward the left (+X)

  figure.running = speed > (figure.running ? RUN_OFF_SPEED : RUN_ON_SPEED);
  figure.runBlend = blendWeight(figure.runBlend, figure.running, dt, RUN_BLEND_TIME, RUN_BLEND_TIME);

  // Pose: running plus whatever the figure is busy with.
  const breathe = Math.sin(figure.idle * 2.2);
  const still = 1 - run;
  // Backwards and sideways there is only the quick shuffle.
  pose.runs = ramp(0, 1, figure.runBlend) * ramp(0.2, 0.7, moveF);
  pose.squat = 0;
  pose.wide = 0;
  pose.leanX = 0.16 * run * Math.max(moveF, -0.3) + RUN_LEAN * pose.runs + 0.015 * breathe * still;
  pose.leanZ = 0.02 * Math.sin(figure.idle * 0.9) * still - 0.08 * run * moveS;
  pose.twist = RUN_TWIST * pose.runs * Math.sin(figure.phase);
  pose.split = 0;
  pose.splitSide = 1;
  pose.offX = 0;
  pose.offZ = 0;
  pose.hop = 0;
  pose.pitch = 0;
  pose.air = 0;
  pose.guard = 0;
  pose.wrap = 0;
  pose.grab = 0;
  pose.reach = 0;
  pose.past = 0;
  pose.evade = 0;
  pose.ready = isFlagRunner || player.is_knocked_out ? 0 : ramp(RIDE_SPEED, 0.2, speed);
  if (isFlagRunner) {
    pose.squat = figure.near;
    pose.wide = figure.near;
    pose.leanX += 0.42 * figure.near - 0.24 * figure.close;
    pose.guard = ramp(0, 0.6, figure.near);
    poseEvade(figure, ctx && ctx.seeker, dt);
    figure.backArm = blendWeight(figure.backArm, !!player.is_one_armed, dt, BACK_ARM_TIME, BACK_ARM_TIME);
  } else if (isSeeker) {
    pose.squat = 0.35 * figure.near;
    pose.wide = 0.35 * figure.near;
    pose.leanX += 0.2 * figure.near - 0.15 * figure.close;
    pose.guard = 0.8 * figure.near;
    const runner = ctx && ctx.runner;
    if (runner && !figure.attempt) {
      // bent back by the hand at the shoulder
      const push = Math.max(runner.arms[0].push * (1 - drawnBack(runner, 1)), runner.arms[1].push * (1 - drawnBack(runner, -1)));
      pose.leanX -= PUSH_LEAN * push * figure.close;
    }
    poseAttempt(figure);
  }
  poseTackled(figure);
  poseTackler(figure);
  if (!isFlagRunner) poseBallHandling(figure, held);
  poseStart(figure, breathe);
  const squat = Math.min(1, pose.squat);

  figure.body.position.set(pose.offX, 0, pose.offZ);
  figure.body.rotation.y = figure.yaw;
  const perCycle = figure.scale * poseLegs(figure, speed, moveF, moveS, squat);
  const cadence = perCycle > 1e-4 ? Math.min(speed / perCycle, MAX_CADENCE) : 0;
  // Played backwards (replay room), the steps run backwards too.
  figure.phase = (figure.phase + Math.PI * 2 * (frame.reversed ? 1 - cadence * dt % 1 : cadence * dt)) % (Math.PI * 2);

  figure.torso.rotation.set(pose.leanX, pose.twist, pose.leanZ);
  // Keep looking ahead despite the lean.
  figure.head.rotation.x = -(0.6 + 0.2 * pose.start) * (pose.leanX + pose.pitch);
  figure.headForward = pose.start * (figure.hips.position.z + HEAD_Y * Math.sin(pose.leanX));
  figure.headDown = pose.start * (HIP_Y - figure.hips.position.y + HEAD_Y * (1 - Math.cos(pose.leanX)));
  figure.face.blink((frame.nowMs || 0) / 1000);

  if (isFlagRunner) {
    // The sock hangs clear of the shorts and trails behind the movement.
    figure.flagPivot.rotation.x = 0.45 + run * (0.35 * moveF + 0.12 * Math.sin(figure.phase * 2));
    figure.flagPivot.rotation.z = -0.35 * run * moveS + 0.06 * Math.sin(figure.idle * 3);
  }

  if (isSeeker) {
    const duel = figure.runnerDist >= 0 && figure.runnerDist < SEEKER_FACE_RANGE && !player.is_knocked_out;
    separateFromRunner(figure, duel ? ctx.runnerSpheres : null, dt);
  }
  poseArms(figure, held, reaching, run, moveF, ctx, frame, dt);
  updateMarkers(figure, player, frame, dt);
}

/**
 * All figures of the match: { group, update(gs, frame), headingOf(id), headShiftOf(id), scaleOf(id),
 * nameHeight(player) }, update once per drawn frame. headingOf: the way a player's figure faces (rad from +y toward +x).
 * headShiftOf: { forward, down } in m, where the start of the game takes the head of the figure; the
 * same for all heights, as nobody shall see more of the pitch for being tall.
 * scaleOf: size of the figure, 1 is FIGURE_HEIGHT. nameHeight: m above the grass, over head or icon.
 */
export function createPlayers() {
  const group = new THREE.Group();
  group.name = 'players';
  const pool = new Map();
  const active = []; // figures on the pitch this frame, without the flag runner
  const ctx = { runner: null, seeker: null, otherSeeker: null, flag: new THREE.Vector3(), runnerSpheres: createBodySpheres(), balls: null };
  let frameNo = 0;

  /** Pooled figure of a player, already standing at this frame's position. */
  function place(id, player) {
    let figure = pool.get(id);
    if (!figure) {
      figure = createFigure();
      pool.set(id, figure);
      group.add(figure.root);
    }
    const pos = player.position || player.pos || player;
    figure.root.position.set(pos.x, 0, pos.y);
    figure.root.visible = true;
    figure.seen = frameNo;
    figure.player = player;
    return figure;
  }

  /** Links every tackler with the nearest opponent who is being tackled. */
  function pairTackles() {
    for (let i = 0; i < active.length; i++) {
      const tackler = active[i];
      if (!tackler.player.is_tackling) continue;
      let best = null;
      let bestDistance = TACKLE_RANGE * TACKLE_RANGE;
      for (let j = 0; j < active.length; j++) {
        const other = active[j];
        if (!other.player.is_tackled || other.player.team === tackler.player.team) continue;
        const d = distanceSq(tackler, other);
        if (d <= bestDistance) { bestDistance = d; best = other; }
      }
      if (!best) continue;
      tackler.partner = best;
      best.partner = tackler;
    }
  }

  function poseActive(figure, frame) {
    figure.posed = frameNo;
    updateFigure(figure, figure.player, frame, false, ctx);
  }

  function sweep(figure, id) {
    if (figure.seen === frameNo) return;
    figure.root.visible = false;
    if (id === FLAG_RUNNER_ID) return;
    // All other geometries and the materials are shared.
    figure.face.dispose();
    group.remove(figure.root);
    pool.delete(id);
  }

  function update(gs, frame) {
    frameNo++;
    active.length = 0;
    ctx.runner = null;
    ctx.seeker = null;
    ctx.otherSeeker = null;
    ctx.balls = (gs && gs.balls) || null;
    if (gs && gs.players) {
      const players = gs.players;
      for (const key in players) {
        const player = players[key];
        if (!player) continue;
        const id = player.id !== undefined ? player.id : key;
        if (roleName(player) === 'seeker' && !gs.seeker_on_pitch) {
          // Keep the figure pooled (and its pose state) while the seeker is off pitch.
          const hidden = pool.get(id);
          if (hidden) {
            hidden.seen = frameNo;
            hidden.root.visible = false;
            hidden.runnerDist = -1;
          }
          continue;
        }
        active.push(place(id, player));
      }
    }
    pairTackles();

    // The runner first: the seekers reach for the flag where it is drawn.
    if (gs && gs.flag_runner && gs.flag_runner_on_pitch) {
      const runner = place(FLAG_RUNNER_ID, gs.flag_runner);
      let bestDistance = Infinity;
      for (let i = 0; i < active.length; i++) {
        if (roleName(active[i].player) !== 'seeker' || active[i].player.is_knocked_out) continue;
        const d = distanceSq(active[i], runner);
        if (d < bestDistance) { bestDistance = d; ctx.otherSeeker = ctx.seeker; ctx.seeker = active[i]; } else ctx.otherSeeker = active[i];
      }
      updateFigure(runner, gs.flag_runner, frame, true, ctx);
      runner.flagPivot.updateWorldMatrix(true, false);
      ctx.flag.set(0, -FLAG_GRIP, 0).applyMatrix4(runner.flagPivot.matrixWorld);
      placeBodySpheres(runner, ctx.runnerSpheres);
      ctx.runner = runner;
    }
    // Tackled players before the others: a tackler's hands go to their drawn back.
    for (let i = 0; i < active.length; i++) {
      if (active[i].tackled > 0 || active[i].player.is_tackled) poseActive(active[i], frame);
    }
    for (let i = 0; i < active.length; i++) {
      if (active[i].posed !== frameNo) poseActive(active[i], frame);
    }
    pool.forEach(sweep);
  }

  function headingOf(id) {
    const figure = pool.get(id);
    return figure ? figure.yaw : 0;
  }

  function headShiftOf(id) {
    const figure = pool.get(id);
    return { forward: figure ? figure.headForward : 0, down: figure ? figure.headDown : 0 };
  }

  function scaleOf(id) {
    const figure = pool.get(id);
    return figure ? figure.scale : 1;
  }

  function nameHeight(player) {
    return FIGURE_HEIGHT * scaleOf(player.id) + (player.dodgeball_immunity ? SHIELD_NAME_UP : NAME_UP);
  }

  return {
    group: group, update: update, headingOf: headingOf, headShiftOf: headShiftOf, scaleOf: scaleOf, nameHeight: nameHeight,
  };
}
