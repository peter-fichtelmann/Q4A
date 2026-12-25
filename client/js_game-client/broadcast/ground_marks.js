// Flat marks painted on the pitch for the broadcast view: beater claim lines and the local
// player's dashed aim line (ports of drawClaimLine and the aim line in rendering.js), and the marks
// for choosing a starting position before the game (drawStartupMarks there).
import * as THREE from './three.js';
import { Config } from '../config.js';
import { State } from '../state.js';
import { roleName } from '../palette.js';

const CLAIM_Y = 0.03;
const AIM_Y = 0.035;
const CLAIM_WIDTH = 0.25;
const CLAIM_ALPHA = 0.5; // bolder than the 2D 0.25: the line is seen at a grazing angle
const AIM_WIDTH = 0.1;
const AIM_ALPHA = 0.35;
const AIM_LENGTH = 80;
const DASH_PERIOD = 1.0; // m: 0.5 m dash + 0.5 m gap

// Solid along the middle, fading to both long edges (v runs across the quad's width).
function makeGlowTexture() {
  const canvas = document.createElement('canvas');
  canvas.width = 4; canvas.height = 64;
  const ctx = canvas.getContext('2d');
  const g = ctx.createLinearGradient(0, 0, 0, 64);
  g.addColorStop(0, 'rgba(255,255,255,0)');
  g.addColorStop(0.35, 'rgba(255,255,255,1)');
  g.addColorStop(0.65, 'rgba(255,255,255,1)');
  g.addColorStop(1, 'rgba(255,255,255,0)');
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 4, 64);
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

// One dash period along u: first half opaque, second half clear.
function makeDashTexture() {
  const canvas = document.createElement('canvas');
  canvas.width = 64; canvas.height = 4;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, 32, 4);
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.wrapS = THREE.RepeatWrapping;
  tex.anisotropy = 8; // the line is viewed nearly edge-on; clamped by the renderer
  return tex;
}

// Lay a flat unit quad from (x0, z0) to (x1, z1).
function placeQuad(mesh, x0, z0, x1, z1, y, width) {
  const dx = x1 - x0; const dz = z1 - z0;
  const len = Math.hypot(dx, dz);
  mesh.position.set((x0 + x1) * 0.5, y, (z0 + z1) * 0.5);
  mesh.rotation.set(0, Math.atan2(-dz, dx), 0);
  mesh.scale.set(Math.max(len, 1e-4), 1, width);
  return len;
}

export function createGroundMarks() {
  const group = new THREE.Group();
  group.name = 'groundMarks';

  // Unit quad in the xz plane: local +x is the line's direction, z its width.
  const quadGeo = new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2);

  const claimMat = new THREE.MeshBasicMaterial({
    map: makeGlowTexture(), transparent: true, opacity: CLAIM_ALPHA, depthWrite: false,
    side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -2,
  });
  let claimColor = '';
  const claimPool = [];

  const aimTex = makeDashTexture();
  const aimMat = new THREE.MeshBasicMaterial({
    map: aimTex, color: 0xffffff, transparent: true, opacity: AIM_ALPHA, depthWrite: false,
    side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -4,
  });
  const aimMesh = new THREE.Mesh(quadGeo, aimMat);
  aimMesh.renderOrder = 1;
  aimMesh.visible = false;
  group.add(aimMesh);

  function claimQuad(i) {
    while (claimPool.length <= i) {
      const m = new THREE.Mesh(quadGeo, claimMat);
      m.renderOrder = 1;
      m.visible = false;
      group.add(m);
      claimPool.push(m);
    }
    return claimPool[i];
  }

  function updateClaimLines(gs, frame, me) {
    let used = 0;
    if (me && roleName(me) === 'beater' && gs.balls && gs.third_dodgeball_id !== undefined &&
        gs.third_dodgeball_id !== null && gs.third_dodgeball_id !== false) {
      const ball = gs.balls[gs.third_dodgeball_id];
      if (ball) {
        const bpos = ball.position || ball.pos || ball;
        const color = frame.colors.claimLine;
        if (color !== claimColor) { claimColor = color; claimMat.color.set(color); }
        for (const pid in gs.players) {
          const player = gs.players[pid];
          if (!player || !player.is_claiming) continue;
          const ppos = player.position || player.pos || player;
          const m = claimQuad(used++);
          placeQuad(m, ppos.x, ppos.y, bpos.x, bpos.y, CLAIM_Y, CLAIM_WIDTH);
          m.visible = true;
        }
      }
    }
    for (let i = used; i < claimPool.length; i++) claimPool[i].visible = false;
  }

  function updateAimLine(gs, frame, me) {
    aimMesh.visible = false;
    if (!me || !me.has_ball || !me.direction) return;
    const dirX = me.direction.x; const dirY = me.direction.y;
    const dm = Math.hypot(dirX, dirY);
    if (!(dm > 0.001)) return;

    const ppos = me.position || me.pos || me;
    let sx = ppos.x; let sy = ppos.y;
    const local = String(frame.localPlayerId);
    if (frame.holders && gs.balls) {
      for (const [ballId, holderId] of frame.holders) {
        if (String(holderId) !== local) continue;
        const ball = gs.balls[ballId];
        if (!ball) continue;
        const bpos = ball.position || ball.pos || ball;
        sx = bpos.x; sy = bpos.y;
        break;
      }
    }
    const ex = sx + AIM_LENGTH * dirX / dm; const ey = sy + AIM_LENGTH * dirY / dm;
    const len = placeQuad(aimMesh, sx, sy, ex, ey, AIM_Y, AIM_WIDTH);
    aimTex.repeat.x = len / DASH_PERIOD;
    aimMesh.visible = true;
  }

  // Before the game: strips on the starting sideline, rings around everybody choosing, the runner line.
  const startupGroup = new THREE.Group();
  startupGroup.visible = false;
  group.add(startupGroup);
  function flatMaterial(opacity) {
    return new THREE.MeshBasicMaterial({
      transparent: true, opacity, depthWrite: false, side: THREE.DoubleSide,
      polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -4,
    });
  }
  const forbiddenMat = flatMaterial(0.4);
  const allowedMat = flatMaterial(0.75);
  const runnerLineMat = flatMaterial(0.9);
  const ringGeo = new THREE.RingGeometry(1.35, 1.75, 32).rotateX(-Math.PI / 2);
  const startupPool = new Map(); // geometry -> meshes

  function updateStartupMarks(gs, frame, me) {
    const { startup } = State;
    startupGroup.visible = Boolean(startup);
    if (!startup) return;
    allowedMat.color.set(frame.colors.positionAllowed);
    forbiddenMat.color.set(frame.colors.positionForbidden);
    const used = new Map();
    const next = (geometry, material, order) => {
      if (!startupPool.has(geometry)) startupPool.set(geometry, []);
      const pool = startupPool.get(geometry);
      const index = used.get(geometry) || 0;
      used.set(geometry, index + 1);
      if (!pool[index]) { pool[index] = new THREE.Mesh(geometry, material); startupGroup.add(pool[index]); }
      const mesh = pool[index];
      mesh.material = material; mesh.renderOrder = order; mesh.visible = true;
      return mesh;
    };
    const { y, half_length: halfLength } = startup.runner_line;
    const midline = Config.PITCH_LENGTH / 2;
    placeQuad(next(quadGeo, runnerLineMat, 1), midline - halfLength, y, midline + halfLength, y, AIM_Y, 0.1);
    const radius = Config.PLAYER_RADIUS;
    if (me && State.localPlayerId in startup.choosing) {
      placeQuad(next(quadGeo, forbiddenMat, 1), 0, radius, Config.PITCH_LENGTH, radius, CLAIM_Y, 2 * radius);
      for (const [low, high] of startup.zones[me.team] || []) {
        placeQuad(next(quadGeo, allowedMat, 2), low - radius, radius, high + radius, radius, AIM_Y, 2 * radius);
      }
    }
    for (const [id, allowed] of Object.entries(startup.choosing)) {
      const player = gs.players[id];
      if (!player) continue;
      const ring = next(ringGeo, allowed ? allowedMat : forbiddenMat, 3);
      ring.position.set(player.position.x, AIM_Y + 0.01, player.position.y);
      ring.scale.set(radius, 1, radius);
    }
    for (const [geometry, pool] of startupPool) for (let i = used.get(geometry) || 0; i < pool.length; i++) pool[i].visible = false;
  }

  function update(gs, frame) {
    const players = (gs && gs.players) || null;
    const me = (players && frame.localPlayerId !== undefined && frame.localPlayerId !== null)
      ? players[frame.localPlayerId] : null;
    if (!players) {
      for (let i = 0; i < claimPool.length; i++) claimPool[i].visible = false;
      aimMesh.visible = false;
      startupGroup.visible = false;
      return;
    }
    updateClaimLines(gs, frame, me);
    updateAimLine(gs, frame, me);
    updateStartupMarks(gs, frame, me);
  }

  return { group, update };
}
