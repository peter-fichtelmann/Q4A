// The player camera: the pitch through the eyes of one player (followed_player.js says whose).
//
// Steering is relative to the picture, as in every view, so the camera has to turn by itself:
// - Steered player: it turns toward where the player is steered to, the faster the further to the
//   side that is. The cursor at the left edge, or A, runs a curve to the left; straight ahead and
//   straight back do not turn, so S runs backwards. On top the user can turn it by dragging.
// - Players that move by themselves (followed by a spectator, knocked out or claiming a dodgeball):
//   it looks along the way they have been running for a moment, the slower that is the more toward
//   the volleyball (seekers: the flag runner), as computer players turn too often to follow every
//   step. Dragging looks around from there.
//
// `yaw` counts like that of the broadcast camera: 0 looks toward -y, turning left is positive.

import * as THREE from './three.js';
import { Config } from '../config.js';
import { State } from '../state.js';
import { isVolleyball, roleName } from '../palette.js';

// --- Tuning -------------------------------------------------------------------------------
const EYE_HEIGHT = 1.72;         // m above the grass
const EYE_BACK = 0.15;           // m behind the middle of the player, so a held ball is in the picture
const FOV_DEG = 66;              // vertical ...
const MAX_WIDE_FOV_DEG = 100;    // ... unless the picture gets wider than this
const TILT = 0.17;               // rad the camera looks down by default
const STEER_TURN_SPEED = 2.6;    // rad/s, steering square to the view
const FOLLOW_RATE = 2;           // 1/s, turning to where such a player looks
const RUN_TAU = 0.8;             // s, averaging of the way they run
const GAZE_PULL = 1.2;           // m/s of running that count as much as the volleyball
const GAZE_NEAR = 3;             // m; it counts less when it is closer
const FOLLOW_TAU = 0.2;          // s, like TURN_TAU
const FOLLOW_MAX_SPEED = 2.8;    // rad/s
const TURN_TAU = 0.12;           // s, turning starts and stops softly
const FACE_BALL_RATE = 6;        // 1/s, turning to the volleyball (reset button)
const FACE_BALL_SECONDS = 1;     // s, that takes at most
const LABEL_MIN_DEPTH = 16;      // m; labels of anything closer do not grow any further
const MAX_AIM_DISTANCE = 60;     // m; the cursor at the horizon or in the sky points this far
// ------------------------------------------------------------------------------------------

const DEG = Math.PI / 180;
const MIN_DEPTH = 0.1; // m in front of the camera; closer or behind counts as out of the picture

function wrapAngle(a) {
  return Math.atan2(Math.sin(a), Math.cos(a));
}

function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

/** Camera yaw that looks in the pitch direction (dx, dy). */
function yawToward(dx, dy) {
  return Math.atan2(-dx, -dy);
}

export function createPlayerCamera() {
  const camera = new THREE.PerspectiveCamera(FOV_DEG, 16 / 9, 0.1, 600);
  camera.rotation.order = 'YXZ'; // turn first, then tilt
  const scratch = new THREE.Vector3();
  let playerId = null;
  let yaw = 0;        // without what the user looks around by (State.view.lookYaw)
  let turnSpeed = 0;  // rad/s
  let faceBallFor = 0; // s left
  let runX = 0; let runY = 0; // m/s, averaged

  /** Turning speed (rad/s) wanted for a player steered in the pitch direction `d`. */
  function steeringTurn(d) {
    if (State.view.turning || !d || Math.hypot(d.x, d.y) < 1e-3) return 0;
    const angle = wrapAngle(yawToward(d.x, d.y) - yaw);
    const backward = Math.max(0, -Math.cos(angle));
    return STEER_TURN_SPEED * Math.sin(angle) * (1 - backward);
  }

  /** Camera yaw at which a player who moves by themselves looks around; the present one if nothing draws them. */
  function gazeYaw(gs, player) {
    const seeking = roleName(player) === 'seeker' && gs.flag_runner_on_pitch && gs.flag_runner;
    const target = seeking || Object.values(gs.balls || {}).find(isVolleyball);
    let x = runX; let y = runY;
    if (target) {
      const dx = target.position.x - player.position.x; const dy = target.position.y - player.position.y;
      const pull = GAZE_PULL / Math.max(GAZE_NEAR, Math.hypot(dx, dy));
      x += dx * pull; y += dy * pull;
    }
    return Math.hypot(x, y) < 0.3 ? yaw : yawToward(x, y);
  }

  /** `heading` and `headShift`: headingOf and headShiftOf of the figure (players.js). */
  function update(gs, id, heading, headShift, dt, aspect) {
    const player = gs.players && gs.players[id];
    if (!player) return;
    const view = State.view;
    const pos = player.position;
    // `heading` counts from +y; the camera's yaw from -y.
    const velocity = player.drawn_velocity || player.velocity;
    const ratio = Number(Config.GAME_TIME_TO_REAL_TIME_RATIO) || 1;
    const blend = id !== playerId ? 1 : 1 - Math.exp(-dt / RUN_TAU);
    runX += (velocity.x * ratio - runX) * blend;
    runY += (velocity.y * ratio - runY) * blend;
    const steered = id === State.localPlayerId && !player.is_knocked_out && !player.is_claiming;
    if (id !== playerId) {
      playerId = id;
      yaw = wrapAngle(heading + Math.PI);
      if (!steered) yaw = gazeYaw(gs, player);
      turnSpeed = 0;
      faceBallFor = 0;
      view.lookYaw = 0;
    }
    if (steered) { yaw = wrapAngle(yaw + view.lookYaw); view.lookYaw = 0; }

    if (view.faceBall) { view.faceBall = false; faceBallFor = steered ? FACE_BALL_SECONDS : 0; }
    const ball = faceBallFor > 0 ? Object.values(gs.balls || {}).find(isVolleyball) : null;
    if (ball) {
      faceBallFor -= dt;
      const off = wrapAngle(yawToward(ball.position.x - pos.x, ball.position.y - pos.y) - yaw);
      yaw += off * (1 - Math.exp(-FACE_BALL_RATE * dt));
      turnSpeed = 0;
    } else {
      const wanted = steered
        ? steeringTurn(player.direction)
        : clamp(wrapAngle(gazeYaw(gs, player) - yaw) * FOLLOW_RATE, -FOLLOW_MAX_SPEED, FOLLOW_MAX_SPEED);
      turnSpeed += (wanted - turnSpeed) * (1 - Math.exp(-dt / (steered ? TURN_TAU : FOLLOW_TAU)));
      yaw = wrapAngle(yaw + turnSpeed * dt);
    }

    const drawnYaw = yaw + view.lookYaw;
    camera.position.set(
      pos.x + EYE_BACK * Math.sin(drawnYaw) + headShift.forward * Math.sin(heading),
      EYE_HEIGHT - headShift.down,
      pos.y + EYE_BACK * Math.cos(drawnYaw) + headShift.forward * Math.cos(heading),
    );
    camera.rotation.set(-(TILT + view.lookTilt), drawnYaw, 0);
    camera.aspect = aspect;
    camera.fov = Math.min(FOV_DEG, 2 * Math.atan(Math.tan(MAX_WIDE_FOV_DEG * DEG / 2) / aspect) / DEG);
    camera.updateProjectionMatrix();
    camera.updateMatrixWorld(true);
  }

  /** Pixels per metre at one metre in front of the camera. */
  function focalLength() {
    return (Config.CANVAS_HEIGHT / 2) / Math.tan(camera.fov * DEG / 2);
  }

  // Pitch <-> canvas pixels, the same functions as the broadcast camera's (camera.js).
  const projection = {
    worldToScreen(x, y, h = 0) {
      scratch.set(x, h, y).applyMatrix4(camera.matrixWorldInverse); // camera looks along -z
      const depth = -scratch.z;
      const midX = Config.CANVAS_WIDTH / 2; const midY = Config.CANVAS_HEIGHT / 2;
      if (depth > MIN_DEPTH) {
        const perMeter = focalLength() / depth;
        return { x: midX + scratch.x * perMeter, y: midY - scratch.y * perMeter };
      }
      // Beside or behind the player: far outside, sideways or below, where the arrows point.
      const angle = Math.atan2(scratch.x, depth);
      const far = 4 * Math.max(Config.CANVAS_WIDTH, Config.CANVAS_HEIGHT);
      return { x: midX + Math.sin(angle) * far, y: midY - Math.min(0, Math.cos(angle)) * far };
    },
    /** The point on the grass under a canvas pixel, MAX_AIM_DISTANCE away at most. */
    screenToWorld(px, py) {
      scratch.set(px / Config.CANVAS_WIDTH * 2 - 1, 1 - py / Config.CANVAS_HEIGHT * 2, 0.5)
        .unproject(camera).sub(camera.position).normalize();
      const flat = Math.max(1e-6, Math.hypot(scratch.x, scratch.z));
      const distance = scratch.y < 0
        ? Math.min(MAX_AIM_DISTANCE, camera.position.y * flat / -scratch.y) : MAX_AIM_DISTANCE;
      return {
        x: camera.position.x + scratch.x / flat * distance,
        y: camera.position.z + scratch.z / flat * distance,
      };
    },
    pxPerMeterAt(x, y) {
      scratch.set(x, 0, y).applyMatrix4(camera.matrixWorldInverse);
      return focalLength() / Math.max(LABEL_MIN_DEPTH, -scratch.z);
    },
    // About the size of the labels in the other views.
    refScale() { return Config.CANVAS_HEIGHT / Config.PITCH_WIDTH; },
    /** Direction of view as drawn right now (rad), for keys and joystick. */
    yaw() { return yaw + State.view.lookYaw; },
  };

  /** Look at the play afresh with the next update, as for a new player. */
  function reset() {
    playerId = null;
  }

  return { camera, update, reset, projection };
}
