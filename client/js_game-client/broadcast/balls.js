// Balls for the broadcast view. The simulation is flat, so the height a ball is drawn at is
// invented for looks; the blob shadow and team ring on the grass always mark its true 2D position.
import * as THREE from './three.js';
import { Config } from '../config.js';
import { isDodgeball, isHeld, dodgeballTeam, flyingDodgeballTeam, isCaughtByOpponent } from '../palette.js';

// Held balls: for a figure of size 1, others hold them higher or lower (frame.scaleOf).
const HAND_HEIGHT = 1.15;
const WINDUP_HEIGHT = 1.9; // local player's held ball at full charge
const WINDUP_HEIGHT_OWN_EYES = 1.4; // the same seen by that player, clear of what they aim at
const FLIGHT_HEIGHT = 1.3;
const REST_SPEED = 1.5; // m/s real: below this a free volleyball rolls on the grass
const FLIGHT_SPEED = 5.0; // m/s real: above this it flies at FLIGHT_HEIGHT
const HEIGHT_TAU = 0.15; // s, easing of the drawn height
const RELEASE_TAU = 0.06; // s, a released ball gets from where its holder's figure had it to its true position
// A free dodgeball stays in the air as long as it can beat somebody and lies or bounces on the
// grass once it cannot: a player can tell the two apart by the height alone.
const GRAVITY = 9.81; // m/s^2
const BOUNCE = 0.45; // share of the vertical speed kept when a dodgeball hits the grass
const MIN_BOUNCE_SPEED = 0.8; // m/s: a slower bounce ends in rolling
const RISE_SECONDS = 0.3; // a falling ball flies on if it stays dangerous this much longer than it falls
const GAP_MS = 500; // after a longer time without a picture heights start afresh
const HOOP_REACH_X = 3.0; // m before/after a hoop's x where shots are lifted into the ring
const HOOP_MARGIN_Y = 0.25; // m beyond the inner radius over which the lift fades out
const SHADOW_Y = 0.03;
const RING_Y = 0.04;
const DEAD_ALPHA = 0.5;
const SHADOW_ALPHA = 0.55;

function smoothstep(e0, e1, v) {
  const t = Math.min(1, Math.max(0, (v - e0) / (e1 - e0)));
  return t * t * (3 - 2 * t);
}

// Equirectangular seam texture: white base so material.color tints it, darker seams show the spin.
function makeSeamTexture(curves, seamColor) {
  const canvas = document.createElement('canvas');
  canvas.width = 256; canvas.height = 128;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, 256, 128);
  ctx.strokeStyle = seamColor;
  ctx.lineWidth = 5;
  for (const c of curves) {
    ctx.beginPath();
    for (let x = 0; x <= 256; x += 4) {
      const y = c.y + c.amp * Math.sin((x / 256) * Math.PI * 2 * c.freq + c.phase);
      if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.stroke();
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.wrapS = THREE.RepeatWrapping;
  return tex;
}

function makeShadowTexture() {
  const canvas = document.createElement('canvas');
  canvas.width = 64; canvas.height = 64;
  const ctx = canvas.getContext('2d');
  const g = ctx.createRadialGradient(32, 32, 0, 32, 32, 32);
  g.addColorStop(0, 'rgba(0,0,0,1)');
  g.addColorStop(0.5, 'rgba(0,0,0,0.7)');
  g.addColorStop(1, 'rgba(0,0,0,0)');
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 64, 64);
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

/** Real seconds a ball with height `h` (m) and vertical speed `vh` (m/s, up) needs to the grass. */
function fallSeconds(h, vh, r) {
  return (vh + Math.sqrt(vh * vh + 2 * GRAVITY * Math.max(0, h - r))) / GRAVITY;
}

/**
 * Real seconds until a free dodgeball of this speed (m/s real) can no longer beat anybody: 0 if it
 * cannot now. Friction slows it down until the server takes it from its team (BasicLogic.update_ball_velocities).
 */
function dangerousSeconds(ball, speed, timeRatio) {
  if (ball.possession_team === null || ball.possession_team === undefined || ball.is_in_turnover) return 0;
  const threshold = Config.DODGEBALL_DEAD_VELOCITY_THRESHOLD * timeRatio;
  const slowdown = Config.BALL_DEACCELERATION_RATE * timeRatio;
  if (!(threshold > 0) || !(slowdown > 0)) return Infinity;
  return speed > threshold ? Math.log(speed / threshold) / slowdown : 0;
}

export function createBalls() {
  const group = new THREE.Group();
  group.name = 'balls';
  const held = new Map();
  const pool = new Map(); // ball id -> per-ball state and meshes

  const sphereGeo = new THREE.SphereGeometry(1, 28, 18);
  const shadowGeo = new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2);
  const ringGeo = new THREE.RingGeometry(1, 1.45, 48).rotateX(-Math.PI / 2);

  // Volleyball: three wavy panel seams; dodgeball: one subtle seam so its spin reads too.
  const volleyTex = makeSeamTexture([
    { y: 34, amp: 14, freq: 2, phase: 0 },
    { y: 64, amp: 14, freq: 2, phase: Math.PI },
    { y: 94, amp: 14, freq: 2, phase: 0 },
  ], '#7a7a7a');
  const dodgeTex = makeSeamTexture([{ y: 64, amp: 30, freq: 2, phase: 0 }], '#9a9a9a');
  const shadowTex = makeShadowTexture();

  const qDelta = new THREE.Quaternion();
  const axis = new THREE.Vector3();
  let frameId = 0;
  let lastMs = null;

  function createEntry(dodge) {
    const ballMat = new THREE.MeshStandardMaterial({
      map: dodge ? dodgeTex : volleyTex, roughness: 0.5, metalness: 0.0,
    });
    const mesh = new THREE.Mesh(sphereGeo, ballMat);
    // A sun shadow would land away from the true position and mislead; the blob marks it instead.
    mesh.castShadow = false;
    mesh.receiveShadow = false;

    const shadowMat = new THREE.MeshBasicMaterial({
      map: shadowTex, transparent: true, depthWrite: false,
      polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -2,
    });
    const shadow = new THREE.Mesh(shadowGeo, shadowMat);
    shadow.renderOrder = 1;

    const ringMat = new THREE.MeshBasicMaterial({
      transparent: true, depthWrite: false, side: THREE.DoubleSide,
      polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -4,
    });
    const ring = new THREE.Mesh(ringGeo, ringMat);
    ring.renderOrder = 2;
    ring.visible = false;

    group.add(mesh, shadow, ring);
    return {
      dodge, mesh, shadow, ring, ballMat, shadowMat, ringMat,
      h: -1, // height without the hoop lift; -1 = not drawn yet
      vh: 0, falling: false, // dodgeballs: vertical speed (m/s, up), falling or on the grass
      lift: 1, // share of the hoop lift that applies
      seen: 0, dead: null, ballColor: '', ringColor: '',
      flyingTeam: null, flyingSpeed: 0, // the last time it was seen flying at the opponents, m/s
      // What the figure holding it needs. caught: only in the frame in which an opponent of the thrower caught it,
      // { x, height, y } where it was drawn before and its speed (m/s). The figure may move the mesh, by `shift`.
      heldInfo: { x: 0, y: 0, height: 0, radius: 0, mesh, caught: null, shift: new THREE.Vector3() },
    };
  }

  function disposeEntry(e) {
    group.remove(e.mesh, e.shadow, e.ring);
    e.ballMat.dispose(); e.shadowMat.dispose(); e.ringMat.dispose();
  }

  // Weight (0..1) pulling the ball to a hoop's centre height, so shots pass through the ring.
  function hoopBlend(x, y, hoops, out) {
    out.w = 0; out.h = 0;
    if (!hoops) return;
    for (let i = 0; i < hoops.length; i++) {
      const hp = hoops[i];
      const dx = Math.abs(x - hp.x);
      if (dx >= HOOP_REACH_X) continue;
      const dy = Math.abs(y - hp.y);
      const wy = 1 - smoothstep(hp.radius, hp.radius + HOOP_MARGIN_Y, dy);
      if (wy <= 0) continue;
      const w = wy * smoothstep(0, 1, 1 - dx / HOOP_REACH_X);
      if (w > out.w) { out.w = w; out.h = hp.centerHeight; }
    }
  }
  const blend = { w: 0, h: 0 };

  /** Height of a free dodgeball: in the air while it can beat somebody, then down to the grass. */
  function moveFreeDodgeball(e, ball, speed, r, dt, ease, timeRatio) {
    const dangerous = dangerousSeconds(ball, speed, timeRatio);
    if (e.h < 0) {
      e.falling = dangerous <= 0;
      e.h = e.falling ? r : FLIGHT_HEIGHT;
      e.vh = 0; e.lift = e.falling ? 0 : 1;
    } else if (!e.falling) {
      // Let go just early enough to hit the grass when it stops being dangerous.
      const drawn = e.mesh.position.y; // with the hoop lift, which ends here
      if (dangerous <= fallSeconds(drawn, 0, r)) { e.falling = true; e.h = drawn; e.vh = 0; e.lift = 0; }
    } else if (dangerous > fallSeconds(e.h, e.vh, r) + RISE_SECONDS) {
      e.falling = false; // sped up by another ball
    }
    if (!e.falling) {
      e.h += (FLIGHT_HEIGHT - e.h) * ease;
      e.lift += (1 - e.lift) * ease;
      return;
    }
    e.h += e.vh * dt - GRAVITY * dt * dt / 2;
    e.vh -= GRAVITY * dt;
    if (e.h <= r && e.vh <= 0) {
      e.h = r;
      e.vh = -e.vh * BOUNCE;
      if (e.vh < MIN_BOUNCE_SPEED) e.vh = 0;
    }
  }

  function update(gs, frame) {
    frameId++;
    held.clear();
    const balls = (gs && gs.balls) || null;
    const colors = frame.colors;
    const dt = frame.dt;
    const ease = 1 - Math.exp(-dt / HEIGHT_TAU);
    const timeRatio = frame.timeRatio || 1;
    const holders = frame.holders;
    if (frame.restart || (lastMs !== null && frame.nowMs - lastMs > GAP_MS)) for (const e of pool.values()) { e.h = -1; e.flyingTeam = null; e.heldInfo.shift.set(0, 0, 0); }
    lastMs = frame.nowMs;

    if (balls) {
      for (const id in balls) {
        const ball = balls[id];
        if (!ball) continue;
        const dodge = isDodgeball(ball);
        let e = pool.get(id);
        if (e && e.dodge !== dodge) { disposeEntry(e); pool.delete(id); e = null; }
        if (!e) { e = createEntry(dodge); pool.set(id, e); }
        e.seen = frameId;

        const pos = ball.position || ball.pos || ball;
        const px = pos.x; const py = pos.y;
        const realR = dodge ? Config.DODGEBALL_RADIUS : Config.VOLLEYBALL_RADIUS;
        const r = realR || 0.14; // the size of the top-down view

        // Map keys are type-strict; ids may arrive as numbers or as the object's string keys.
        let holderId;
        if (holders) {
          if (ball.id !== undefined) holderId = holders.get(ball.id);
          if (holderId === undefined) holderId = holders.get(id);
        }
        const holding = holderId !== undefined || isHeld(ball);
        const isLocal = holderId !== undefined && frame.localPlayerId !== undefined &&
          frame.localPlayerId !== null && String(holderId) === String(frame.localPlayerId);
        const vel = ball.velocity;
        const speed = (!holding && vel) ? Math.hypot(vel.x || 0, vel.y || 0) * timeRatio : 0;

        const { shift } = e.heldInfo;
        if (!holding) {
          // Let go: it goes on from where the figure had it.
          if (e.h >= 0) e.h = Math.max(r, e.h + shift.y);
          shift.y = 0;
          shift.multiplyScalar(Math.exp(-dt / RELEASE_TAU));
        }

        if (!holding && dodge) {
          moveFreeDodgeball(e, ball, speed, r, dt, ease, timeRatio);
        } else {
          let target;
          if (holding) {
            target = HAND_HEIGHT;
            if (isLocal) {
              const c = Math.min(1, Math.max(0, frame.chargeFraction || 0));
              const top = frame.viewerId === frame.localPlayerId ? WINDUP_HEIGHT_OWN_EYES : WINDUP_HEIGHT;
              target = HAND_HEIGHT + (top - HAND_HEIGHT) * c;
            }
            // In a player's own view the ball is at the same place whatever their height.
            if (holderId !== undefined && holderId !== frame.viewerId) target *= frame.scaleOf(holderId);
          } else {
            target = r + (FLIGHT_HEIGHT - r) * smoothstep(REST_SPEED, FLIGHT_SPEED, speed);
          }
          if (e.h < 0) e.h = target; else e.h += (target - e.h) * ease;
          e.lift += (1 - e.lift) * ease;
          e.falling = false; e.vh = 0;
        }

        // The hoop lift is applied after easing: it depends only on position, so it is continuous
        // and a fast shot is exactly at ring height when it crosses the hoop's x.
        hoopBlend(px, py, frame.hoops, blend);
        const h = e.h + (blend.h - e.h) * blend.w * e.lift;

        e.heldInfo.caught = null;
        if (!holding) {
          e.flyingTeam = flyingDodgeballTeam(ball);
          e.flyingSpeed = speed;
        } else if (holderId !== undefined) {
          if (isCaughtByOpponent(e.flyingTeam, ball)) {
            const from = e.mesh.position;
            e.heldInfo.caught = { x: from.x, height: from.y, y: from.z, speed: e.flyingSpeed };
          }
          e.flyingTeam = null;
        }

        e.mesh.position.set(px, h, py);
        if (!holding) e.mesh.position.add(shift);
        e.mesh.scale.setScalar(r);

        if (speed > 0.01 && dt > 0) {
          // Roll about the horizontal axis perpendicular to the velocity (up x v), world space.
          const inv = 1 / Math.hypot(vel.x, vel.y);
          axis.set(vel.y * inv, 0, -vel.x * inv);
          qDelta.setFromAxisAngle(axis, (frame.reversed ? -speed : speed) * dt / r);
          e.mesh.quaternion.premultiply(qDelta).normalize();
        }

        const dead = !!ball.is_dead;
        if (dead !== e.dead) {
          e.dead = dead;
          e.ballMat.transparent = dead;
          e.ballMat.opacity = dead ? DEAD_ALPHA : 1;
          e.ballMat.needsUpdate = true;
          e.mesh.renderOrder = dead ? 3 : 0;
        }
        const ballColor = dodge ? colors.dodgeball : colors.volleyball;
        if (ballColor !== e.ballColor) { e.ballColor = ballColor; e.ballMat.color.set(ballColor); }

        // Blob shadow: true 2D position, a little fainter the higher the ball is drawn.
        const lift = Math.min(1, Math.max(0, (h - r) / 2));
        e.shadow.position.set(px, SHADOW_Y, py);
        e.shadow.scale.set(r * 2.8, 1, r * 2.8);
        e.shadowMat.opacity = SHADOW_ALPHA * (1 - 0.45 * lift) * (dead ? DEAD_ALPHA : 1);

        const team = dodge ? dodgeballTeam(ball, gs) : null;
        if (team) {
          const ringColor = team === 'A' ? colors.teamA : colors.teamB;
          if (ringColor !== e.ringColor) { e.ringColor = ringColor; e.ringMat.color.set(ringColor); }
          e.ringMat.opacity = dead ? DEAD_ALPHA : 1;
          e.ring.position.set(px, RING_Y, py);
          e.ring.scale.set(r * 1.5, 1, r * 1.5);
          e.ring.visible = true;
        } else {
          e.ring.visible = false;
        }

        if (holderId !== undefined && holderId !== true) {
          const info = e.heldInfo;
          info.x = px; info.y = py; info.height = h; info.radius = r;
          held.set(holderId, info);
        }
      }
    }

    for (const [id, e] of pool) {
      if (e.seen !== frameId) { disposeEntry(e); pool.delete(id); }
    }
  }

  /** Height (m) a ball is drawn at right now, for labels that belong to it; 0 for an unknown id. */
  function heightOf(id) {
    const e = pool.get(id);
    return e ? e.mesh.position.y : 0;
  }

  return { group, held, update, heightOf };
}
