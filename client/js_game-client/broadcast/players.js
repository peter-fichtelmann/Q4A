// Procedural low-poly player figures for the broadcast view, posed from the 2D state.
// createFigure / updateFigure are the seam where a rigged glTF model can replace them later;
// createPlayers().update only pools figures by id.
import * as THREE from './three.js';
import { Config } from '../config.js';
import { teamLetter, roleName } from '../palette.js';

const FLAG_RUNNER_ID = '__flag_runner__';

// Body dimensions (metres). Proportions are exaggerated (big head, thick limbs) because a
// figure is only 40-90 px tall on screen.
const HIP_Y = 0.92;
const HIP_X = 0.1;
const THIGH_LEN = 0.44;
const SHIN_LEN = 0.42;
const SHOULDER_Y = 0.5; // above the hip pivot
const SHOULDER_X = 0.25;
const UPPER_ARM_LEN = 0.29;
const FOREARM_LEN = 0.28; // elbow to hand centre
const HEAD_Y = 0.74; // above the hip pivot
const BALL_REACH_GAP = 0.08; // hand stops at the ball's surface, not its centre

const RUN_FULL_SPEED = 3; // m/s real where the run cycle reaches full amplitude
const MAX_CADENCE = 2.6; // cycles per second
const MOVING_SPEED = 0.4;
const TURN_RATE = 12;
const HOLD_BLEND_TIME = 0.15;
const GHOST_OPACITY = 0.4;
const RING_Y = 0.04;

const SKIN_TONES = ['#ffdbac', '#f1c27d', '#e0ac69', '#c68642', '#a86b3c', '#8d5524'];
const HAIR_COLOURS = ['#1a1208', '#2b1d0e', '#4a3018', '#6b4423', '#a0522d', '#d8b26a'];
const DARK = '#222222';
const FLAG_WHITE = '#ffffff';

// Shared geometries, built once.
const GEO = {
  shorts: new THREE.BoxGeometry(0.4, 0.26, 0.26),
  torso: new THREE.CapsuleGeometry(0.17, 0.26, 4, 10),
  neck: new THREE.CylinderGeometry(0.06, 0.07, 0.12, 8),
  head: new THREE.SphereGeometry(0.15, 12, 10),
  hair: new THREE.SphereGeometry(0.158, 12, 6, 0, Math.PI * 2, 0, Math.PI * 0.5),
  band: new THREE.CylinderGeometry(0.165, 0.165, 0.09, 14, 1, true),
  upperArm: new THREE.CapsuleGeometry(0.06, 0.2, 3, 8),
  forearm: new THREE.CapsuleGeometry(0.052, 0.18, 3, 8),
  hand: new THREE.SphereGeometry(0.06, 8, 6),
  thigh: new THREE.CapsuleGeometry(0.09, 0.28, 3, 8),
  shin: new THREE.CapsuleGeometry(0.072, 0.26, 3, 8),
  sock: new THREE.CylinderGeometry(0.078, 0.078, 0.14, 8),
  shoe: new THREE.BoxGeometry(0.12, 0.08, 0.25),
  flag: new THREE.BoxGeometry(0.12, 0.32, 0.02),
  selectRing: new THREE.RingGeometry(0.5, 0.64, 32),
  immuneRing: new THREE.RingGeometry(0.7, 0.84, 32),
  dome: new THREE.SphereGeometry(1, 16, 12),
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

function hashString(s) {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function flatMaterial(order) {
  return new THREE.MeshBasicMaterial({
    color: '#ffffff', transparent: true, opacity: 0.8, depthWrite: false, side: THREE.DoubleSide,
    polygonOffset: true, polygonOffsetFactor: -2 - order, polygonOffsetUnits: -2 - order,
  });
}

function makeGroundRing(geometry, order) {
  const ring = new THREE.Mesh(geometry, flatMaterial(order));
  ring.rotation.x = -Math.PI / 2;
  ring.position.y = RING_Y + 0.003 * order;
  ring.renderOrder = 1 + order;
  ring.visible = false;
  return ring;
}

/** Builds one figure facing local +Z, feet at y = 0. Pose it with updateFigure. */
export function createFigure() {
  const slots = { jersey: [], shorts: [], skin: [], hair: [], band: [], dark: [], flag: [] };
  const meshes = [];

  function part(geometry, slot, parent, x, y, z) {
    const mesh = new THREE.Mesh(geometry, bodyMaterial(DARK, false));
    mesh.position.set(x || 0, y || 0, z || 0);
    mesh.castShadow = true;
    slots[slot].push(mesh);
    meshes.push(mesh);
    parent.add(mesh);
    return mesh;
  }

  // root: at the 2D position, never rotates; holds the ground markers.
  const root = new THREE.Group();
  // body: heading and bob.
  const body = new THREE.Group();
  root.add(body);

  const hips = new THREE.Group();
  hips.position.y = HIP_Y;
  body.add(hips);
  part(GEO.shorts, 'shorts', hips, 0, 0.02, 0);
  const flag = part(GEO.flag, 'flag', hips, 0, 0, 0);
  // Hang the flag from its top edge so it can swing.
  const flagPivot = new THREE.Group();
  flagPivot.position.set(0, 0.02, -0.14);
  hips.add(flagPivot);
  flagPivot.add(flag);
  flag.position.set(0, -0.16, 0);

  // Torso pivots at the hips so the lean does not move the legs.
  const torso = new THREE.Group();
  hips.add(torso);
  const chest = part(GEO.torso, 'jersey', torso, 0, 0.3, 0);
  chest.scale.set(1.3, 1, 0.82);
  part(GEO.neck, 'skin', torso, 0, 0.6, 0);
  const head = new THREE.Group();
  head.position.y = HEAD_Y;
  torso.add(head);
  part(GEO.head, 'skin', head, 0, 0, 0);
  part(GEO.hair, 'hair', head, 0, 0.02, -0.012);
  const band = part(GEO.band, 'band', head, 0, 0.045, 0);

  function arm(side) {
    const shoulder = new THREE.Group();
    shoulder.position.set(side * SHOULDER_X, SHOULDER_Y, 0);
    torso.add(shoulder);
    part(GEO.upperArm, 'jersey', shoulder, 0, -UPPER_ARM_LEN * 0.5, 0);
    const elbow = new THREE.Group();
    elbow.position.y = -UPPER_ARM_LEN;
    shoulder.add(elbow);
    part(GEO.forearm, 'skin', elbow, 0, -0.13, 0);
    part(GEO.hand, 'skin', elbow, 0, -FOREARM_LEN, 0);
    return { shoulder: shoulder, elbow: elbow, side: side };
  }

  function leg(side) {
    const hip = new THREE.Group();
    hip.position.set(side * HIP_X, 0, 0);
    hips.add(hip);
    part(GEO.thigh, 'skin', hip, 0, -0.2, 0);
    const knee = new THREE.Group();
    knee.position.y = -THIGH_LEN;
    hip.add(knee);
    part(GEO.shin, 'skin', knee, 0, -0.18, 0);
    part(GEO.sock, 'dark', knee, 0, -SHIN_LEN + 0.07, 0);
    part(GEO.shoe, 'dark', knee, 0, -SHIN_LEN - 0.02, 0.05);
    return { hip: hip, knee: knee };
  }

  // Facing +Z, the figure's left is +X.
  const armL = arm(1);
  const armR = arm(-1);
  const legL = leg(1);
  const legR = leg(-1);

  const selectRing = makeGroundRing(GEO.selectRing, 0);
  const immuneRing = makeGroundRing(GEO.immuneRing, 1);
  root.add(selectRing);
  root.add(immuneRing);
  const dome = new THREE.Mesh(GEO.dome, new THREE.MeshBasicMaterial({
    color: '#ffffff', transparent: true, opacity: 0.15, depthWrite: false,
  }));
  dome.position.y = 0.95;
  dome.scale.set(0.75, 1.0, 0.75);
  dome.renderOrder = 3;
  dome.visible = false;
  root.add(dome);

  return {
    root: root, body: body, hips: hips, torso: torso, head: head, band: band, flag: flag,
    flagPivot: flagPivot, arms: [armL, armR], legs: [legL, legR], slots: slots, meshes: meshes,
    selectRing: selectRing, immuneRing: immuneRing, dome: dome,
    // Look and animation state.
    jerseyColour: '', shortsColour: '', bandColour: '', skinColour: '', hairColour: '',
    ghost: null, isFlagRunner: false, styledId: null,
    yaw: 0, headingSet: false, phase: 0, idle: 0, amp: 0,
    hold: 0, holdSide: 1, holdTarget: new THREE.Vector3(0, 1.2, 0.5), holdValid: false,
    seen: 0,
  };
}

function setSlot(figure, slot, colour, ghost) {
  const mat = bodyMaterial(colour, ghost);
  const list = figure.slots[slot];
  for (let i = 0; i < list.length; i++) list[i].material = mat;
}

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
    const h = hashString(id);
    figure.skinColour = SKIN_TONES[h % SKIN_TONES.length];
    figure.hairColour = HAIR_COLOURS[(h >>> 8) % HAIR_COLOURS.length];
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
  setSlot(figure, 'hair', figure.hairColour, ghost);
  setSlot(figure, 'dark', DARK, ghost);
  setSlot(figure, 'flag', FLAG_WHITE, ghost);
  figure.band.visible = !isFlagRunner;
  figure.flag.visible = isFlagRunner;
  for (let i = 0; i < figure.meshes.length; i++) figure.meshes[i].castShadow = !ghost;
}

function wrapAngle(a) {
  while (a > Math.PI) a -= Math.PI * 2;
  while (a < -Math.PI) a += Math.PI * 2;
  return a;
}

function setRingColour(mesh, colour) {
  if (mesh.userData.colour !== colour) {
    mesh.material.color.set(colour);
    mesh.userData.colour = colour;
  }
}

// Temps for the hot path.
const _ball = new THREE.Vector3();
const _dir = new THREE.Vector3();
const _pole = new THREE.Vector3();
const _ax = new THREE.Vector3();
const _ay = new THREE.Vector3();
const _az = new THREE.Vector3();
const _m = new THREE.Matrix4();
const _qIk = new THREE.Quaternion();
const _qBend = new THREE.Quaternion();
const _euler = new THREE.Euler();
const _xAxis = new THREE.Vector3(1, 0, 0);

/**
 * Two-bone reach toward figure.holdTarget (torso space): sets the shoulder quaternion into
 * _qIk and returns the elbow bend angle (positive = bent).
 */
function solveReach(arm, target) {
  _dir.set(target.x - arm.side * SHOULDER_X, target.y - SHOULDER_Y, target.z);
  let dist = _dir.length();
  if (dist < 1e-4) _dir.set(0, -1, 0.3);
  _dir.normalize();
  const maxReach = UPPER_ARM_LEN + FOREARM_LEN - 0.001;
  dist = Math.min(Math.max(dist - BALL_REACH_GAP, 0.2), maxReach);
  const l1 = UPPER_ARM_LEN;
  const l2 = FOREARM_LEN;
  const cosElbow = (l1 * l1 + l2 * l2 - dist * dist) / (2 * l1 * l2);
  const bend = Math.PI - Math.acos(Math.min(1, Math.max(-1, cosElbow)));
  const cosAlpha = (l1 * l1 + dist * dist - l2 * l2) / (2 * l1 * dist);
  const alpha = Math.acos(Math.min(1, Math.max(-1, cosAlpha)));

  // Limb frame: -Y along the reach direction; the elbow juts toward -Z, so aim -Z at a
  // pole that is outward, down and a little back.
  _ay.copy(_dir).negate();
  _pole.set(arm.side * 0.7, -1, -0.3);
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

/** Poses one figure from a player (or the flag runner) for this frame. */
export function updateFigure(figure, player, frame, isFlagRunner) {
  const dt = frame.dt || 0;
  const timeRatio = frame.timeRatio || 1;
  applyLook(figure, player, frame, !!isFlagRunner);

  const pos = player.position || player.pos || player;
  figure.root.position.set(pos.x, 0, pos.y);

  // Heading.
  const vel = player.velocity || player.vel;
  const vx = vel ? vel.x * timeRatio : 0;
  const vy = vel ? vel.y * timeRatio : 0;
  const speed = Math.sqrt(vx * vx + vy * vy);
  if (!figure.headingSet) {
    figure.yaw = Math.PI / 2 - (pos.x < Config.PITCH_LENGTH / 2 ? 0 : Math.PI);
    figure.headingSet = true;
  }
  let targetYaw = null;
  if (speed > MOVING_SPEED) {
    targetYaw = Math.PI / 2 - Math.atan2(vy, vx);
  } else if (player.id === frame.localPlayerId && player.direction) {
    const d = player.direction;
    if (d.x * d.x + d.y * d.y > 1e-8) targetYaw = Math.PI / 2 - Math.atan2(d.y, d.x);
  }
  if (targetYaw !== null) {
    figure.yaw = wrapAngle(figure.yaw + wrapAngle(targetYaw - figure.yaw) * (1 - Math.exp(-TURN_RATE * dt)));
  }
  figure.body.rotation.y = figure.yaw;

  // Run cycle.
  const targetAmp = Math.min(1, speed / RUN_FULL_SPEED);
  figure.amp += (targetAmp - figure.amp) * (1 - Math.exp(-8 * dt));
  const amp = figure.amp;
  const cadence = Math.min(speed / (1.2 + 0.25 * speed), MAX_CADENCE);
  figure.phase = (figure.phase + Math.PI * 2 * cadence * dt) % (Math.PI * 2);
  figure.idle = (figure.idle + dt) % 1000;
  const s = Math.sin(figure.phase);
  const c = Math.cos(figure.phase);
  const still = 1 - amp;
  const breathe = Math.sin(figure.idle * 2.2);

  figure.body.position.y = amp * 0.045 * Math.abs(s);
  figure.torso.rotation.x = 0.16 * amp + 0.015 * breathe * still;
  figure.torso.rotation.z = 0.02 * Math.sin(figure.idle * 0.9) * still;
  figure.head.rotation.x = -0.1 * amp; // keep looking ahead despite the lean

  const thighAmp = 0.6 * amp;
  for (let i = 0; i < 2; i++) {
    const sign = i === 0 ? 1 : -1; // left leg forward while sin > 0
    const leg = figure.legs[i];
    leg.hip.rotation.x = -thighAmp * s * sign;
    leg.knee.rotation.x = amp * (0.2 + 1.2 * Math.max(0, c * sign)) + 0.05 * still;
  }

  // Flag tail streams back with speed and flaps with the stride.
  if (figure.isFlagRunner) {
    figure.flagPivot.rotation.x = 0.15 + 0.9 * amp + 0.15 * amp * s;
  }

  // Ball reach blend.
  const held = frame.held && player.id !== undefined ? frame.held.get(player.id) : null;
  if (held) {
    figure.torso.updateWorldMatrix(true, false);
    _ball.set(held.x, held.height, held.y);
    figure.torso.worldToLocal(_ball);
    figure.holdTarget.copy(_ball);
    figure.holdSide = _ball.x >= 0 ? 1 : -1;
    figure.holdValid = true;
  }
  const holdStep = dt / HOLD_BLEND_TIME;
  figure.hold = held ? Math.min(1, figure.hold + holdStep) : Math.max(0, figure.hold - holdStep);

  const armAmp = 0.7 * amp;
  for (let i = 0; i < 2; i++) {
    const arm = figure.arms[i];
    const sign = i === 0 ? 1 : -1; // left arm swings back while the left leg is forward
    const swing = armAmp * s * sign;
    const restOut = arm.side * (0.12 + 0.03 * breathe * still);
    _euler.set(swing, 0, restOut);
    arm.shoulder.quaternion.setFromEuler(_euler);
    let elbow = 0.2 + 1.0 * amp + 0.15 * amp * Math.max(0, -s * sign);
    if (figure.hold > 0 && figure.holdValid && arm.side === figure.holdSide) {
      const bend = solveReach(arm, figure.holdTarget);
      const t = figure.hold * figure.hold * (3 - 2 * figure.hold);
      arm.shoulder.quaternion.slerp(_qIk, t);
      elbow += (bend - elbow) * t;
    }
    arm.elbow.rotation.x = -elbow;
  }
  if (figure.hold === 0) figure.holdValid = false;

  // Ground markers.
  const colors = frame.colors;
  const selected = player.id !== undefined && player.id === frame.localPlayerId;
  figure.selectRing.visible = selected;
  if (selected) {
    setRingColour(figure.selectRing, colors.selectedPlayer);
    figure.selectRing.material.opacity = 0.85;
  }
  const immune = !!player.dodgeball_immunity;
  figure.immuneRing.visible = immune;
  figure.dome.visible = immune;
  if (immune) {
    const nowMs = frame.nowMs || 0;
    const tri = 1 - Math.abs(((nowMs % 2000) / 1000) - 1);
    setRingColour(figure.immuneRing, colors.immunityShield);
    setRingColour(figure.dome, colors.immunityShield);
    figure.immuneRing.material.opacity = 0.3 + 0.6 * tri;
    figure.dome.material.opacity = 0.06 + 0.14 * tri;
  }
}

function disposeFigure(figure) {
  figure.selectRing.material.dispose();
  figure.immuneRing.material.dispose();
  figure.dome.material.dispose();
}

export function createPlayers() {
  const group = new THREE.Group();
  group.name = 'players';
  const pool = new Map();
  let frameNo = 0;

  function show(id, player, frame, isFlagRunner) {
    let figure = pool.get(id);
    if (!figure) {
      figure = createFigure();
      pool.set(id, figure);
      group.add(figure.root);
    }
    figure.seen = frameNo;
    figure.root.visible = true;
    updateFigure(figure, player, frame, isFlagRunner);
  }

  function update(gs, frame) {
    frameNo++;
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
          }
          continue;
        }
        show(id, player, frame, false);
      }
    }
    if (gs && gs.flag_runner && gs.flag_runner_on_pitch) {
      show(FLAG_RUNNER_ID, gs.flag_runner, frame, true);
    }
    pool.forEach(function (figure, id) {
      if (figure.seen === frameNo) return;
      if (id === FLAG_RUNNER_ID) {
        figure.root.visible = false;
        return;
      }
      group.remove(figure.root);
      disposeFigure(figure);
      pool.delete(id);
    });
  }

  return { group: group, update: update };
}
