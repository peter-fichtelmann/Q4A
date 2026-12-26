// The broadcast camera: high up behind a sideline, looking across the pitch, like the main
// camera of a TV match.
//
// It looks at a pivot on the pitch that follows the play, and the user can turn it around
// that pivot (State.view.yaw) and raise or lower it (State.view.elevation). At yaw 0 it
// stands behind the y = PITCH_WIDTH sideline: right on screen is +x and up on screen is -y,
// exactly as in the top-down view. For any other yaw view.js turns key and joystick steering
// along, so up on the stick is always up on the screen.

import * as THREE from './three.js';
import { Config } from '../config.js';
import { State } from '../state.js';
import { isVolleyball } from '../palette.js';

// --- Tuning -------------------------------------------------------------------------------
const CAMERA_HEIGHT = 22;        // m above the grass at the default elevation
const CAMERA_BACK = 20;          // m behind the near sideline there
// Picture kept free beyond the far sideline (heads, hoops and names stick up there) and
// in front of the near one, in degrees of the vertical field of view.
const MARGIN_FAR_DEG = 4.5;
const MARGIN_NEAR_DEG = 2.5;
const FOLLOW_STIFFNESS = 4.5;    // 1/s, how quickly the camera catches up with what it follows
const TILT_RATE = 3.0;           // 1/s, tilt and zoom
const TURN_RATE = 16;            // 1/s, how closely the camera follows the user's drag
const PLAYER_WEIGHT = 0.65;      // focus between the steered player (1) and the volleyball (0)
const FOCUS_PLAYER_WEIGHT = 0.5; // the same with State.view.focus in place of the volleyball
const PLAYER_KEEP_INSIDE = 0.72; // the steered player stays within this share of the half picture width
// Zoomed in on a small screen there is little picture to share: stay close to the steered player.
const ZOOMED_PLAYER_WEIGHT = 0.9;
const ZOOMED_PLAYER_KEEP_INSIDE = 0.4;
const END_LINE_MARGIN = 6;       // m of surroundings shown beyond an end line at most
const PIVOT_FROM_END = 14;       // m the pivot stays away from the end lines when looking along the pitch
const PIVOT_SIDE_SHIFT = 6;      // m the pivot may leave the middle of the pitch width then
// Looking along the pitch, the steered player stays this far (m) inside the visible depth.
const DEPTH_NEAR = 12;
const DEPTH_FAR = 22;
const HUD_SCALE = 0.75;          // HUD label size relative to the picture scale at mid-pitch
// ------------------------------------------------------------------------------------------

const DEG = Math.PI / 180;
const MIN_DEPTH = 0.5; // m in front of the camera; closer or behind counts as out of the picture

function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

function positionOf(entity) {
  return entity.position || entity.pos || entity;
}

/** Elevation (rad) of the camera above its pivot before the user changes it. */
export function defaultElevation() {
  return Math.atan2(CAMERA_HEIGHT, Config.PITCH_WIDTH / 2 + CAMERA_BACK);
}

export function createCameraRig() {
  const camera = new THREE.PerspectiveCamera(32, 16 / 9, 1, 600);
  camera.rotation.order = 'YXZ'; // turn first, then tilt
  const scratch = new THREE.Vector3();
  let started = false;
  let pivotX = 0; let pivotY = 0;   // pitch position the camera turns around
  let speedX = 0; let speedY = 0;   // m/s of the pivot
  let yaw = 0; let elevation = 0;   // as drawn; they ease toward State.view
  let pitch = 0;                    // rad the camera looks down from the horizon
  let fov = 32 * DEG;               // vertical field of view, rad
  let height = CAMERA_HEIGHT;       // m above the grass
  let radius = 0;                   // m from the pivot, along the ground

  /** Metres a pitch position lies toward the camera from the pivot. */
  function towardCamera(x, y) {
    return (x - pivotX) * Math.sin(yaw) + (y - pivotY) * Math.cos(yaw);
  }

  /** Distance (m) in front of the camera of a point on the grass `toward` metres from the pivot. */
  function depthAt(toward) {
    return height * Math.sin(pitch) + (radius - toward) * Math.cos(pitch);
  }

  /** Half the width (m) of the picture at that depth. */
  function halfWidthAt(toward) {
    return Math.max(1, depthAt(toward)) * Math.tan(fov / 2) * camera.aspect;
  }

  /**
   * Shift the wanted pivot x so that coefficient * (playerX - pivotX) + rest lies in
   * [low, high]. Directions the pivot's x hardly moves in are left alone.
   */
  function keepWithin(wantedX, playerX, coefficient, rest, low, high) {
    if (Math.abs(coefficient) < 0.25) return wantedX;
    const a = playerX - (low - rest) / coefficient;
    const b = playerX - (high - rest) / coefficient;
    return clamp(wantedX, Math.min(a, b), Math.max(a, b));
  }

  /** Critically damped, so the pan starts and stops softly. */
  function follow(value, speed, wanted, dt) {
    const w = FOLLOW_STIFFNESS;
    const decay = Math.exp(-w * dt);
    const off = value - wanted;
    const c = speed + w * off;
    return [wanted + (off + c * dt) * decay, (speed - w * c * dt) * decay];
  }

  function update(gs, dt, aspect) {
    const width = Config.PITCH_WIDTH;
    const length = Config.PITCH_LENGTH;
    const me = (State.localPlayerId && gs.players) ? gs.players[State.localPlayerId] : null;
    let ball = null;
    for (const candidate of Object.values(gs.balls || {})) {
      if (isVolleyball(candidate)) { ball = candidate; break; }
    }
    const first = !started;
    started = true;

    // Where the user turned the camera to.
    const wantedElevation = State.view.elevation === null ? defaultElevation() : State.view.elevation;
    const turn = first ? 1 : 1 - Math.exp(-TURN_RATE * dt);
    yaw += (State.view.yaw - yaw) * turn;
    elevation += (wantedElevation - elevation) * turn;
    const distance = Math.hypot(CAMERA_HEIGHT, width / 2 + CAMERA_BACK);
    height = distance * Math.sin(elevation);
    radius = distance * Math.cos(elevation);
    const sin = Math.sin(yaw); const cos = Math.cos(yaw);

    // Tilt and zoom: by default as much depth as the pitch is wide, from sideline to sideline.
    const nearAngle = Math.atan2(height, radius - width / 2) + MARGIN_NEAR_DEG * DEG;
    const farAngle = Math.atan2(height, radius + width / 2) - MARGIN_FAR_DEG * DEG;
    let wantedFov = nearAngle - farAngle;
    let wantedPitch = (nearAngle + farAngle) / 2;
    // On a small screen the top-down view shows only part of the pitch around the steered
    // player (viewport.js); here the camera zooms in by the same share and tilts after them.
    const zoomed = !!(State.viewport.enabled && me);
    if (zoomed) {
      const share = clamp(State.viewport.worldWidth / length, 0.5, 1);
      wantedFov *= share;
      const at = positionOf(me);
      const toPlayer = Math.atan2(height, radius - towardCamera(at.x, at.y));
      wantedPitch = clamp(toPlayer, farAngle + wantedFov / 2, nearAngle - wantedFov / 2);
    }
    // While the user turns the camera the tilt has to keep up with it.
    const settled = Math.abs(wantedElevation - elevation) + Math.abs(State.view.yaw - yaw) < 0.002;
    const blend = first ? 1 : 1 - Math.exp(-(settled ? TILT_RATE : TURN_RATE) * dt);
    fov += (wantedFov - fov) * blend;
    pitch += (wantedPitch - pitch) * blend;
    camera.fov = fov / DEG;
    camera.aspect = aspect;

    // Follow the play: between the steered player and the volleyball.
    let wantedX = length / 2;
    let wantedY = width / 2;
    const mePos = me ? positionOf(me) : null;
    const focus = State.view.focus ? State.view.focus() : null;
    const ballPos = focus || (ball ? positionOf(ball) : null);
    const playerWeight = zoomed ? ZOOMED_PLAYER_WEIGHT : (focus ? FOCUS_PLAYER_WEIGHT : PLAYER_WEIGHT);
    if (mePos && ballPos) {
      wantedX = mePos.x * playerWeight + ballPos.x * (1 - playerWeight);
      wantedY = mePos.y * playerWeight + ballPos.y * (1 - playerWeight);
    } else if (mePos || ballPos) {
      wantedX = (mePos || ballPos).x;
      wantedY = (mePos || ballPos).y;
    }
    // Across the pitch the whole width is in the picture anyway, so the pivot stays in the
    // middle; it leaves it only as far as the camera looks along the pitch.
    const shift = PIVOT_SIDE_SHIFT * Math.abs(sin);
    wantedY = clamp(wantedY, width / 2 - shift, width / 2 + shift);
    // No further toward an end line than it takes to show it ...
    const reach = (halfWidthAt(0) - END_LINE_MARGIN) * Math.abs(cos) + PIVOT_FROM_END * Math.abs(sin);
    wantedX = reach >= length / 2 ? length / 2 : clamp(wantedX, reach, length - reach);
    // ... but the steered player is never left out of the picture.
    if (mePos) {
      const side = mePos.y - wantedY;
      wantedX = keepWithin(wantedX, mePos.x, sin, side * cos, -DEPTH_FAR, DEPTH_NEAR);
      const toward = (mePos.x - wantedX) * sin + side * cos;
      const keep = halfWidthAt(toward) * (zoomed ? ZOOMED_PLAYER_KEEP_INSIDE : PLAYER_KEEP_INSIDE);
      wantedX = keepWithin(wantedX, mePos.x, cos, -side * sin, -keep, keep);
    }
    if (first) { pivotX = wantedX; pivotY = wantedY; speedX = speedY = 0; }
    [pivotX, speedX] = follow(pivotX, speedX, wantedX, dt);
    [pivotY, speedY] = follow(pivotY, speedY, wantedY, dt);

    camera.position.set(pivotX + radius * sin, height, pivotY + radius * cos);
    camera.rotation.set(-pitch, yaw, 0);
    camera.updateProjectionMatrix();
    camera.updateMatrixWorld(true);
  }

  // Pitch <-> canvas pixels for the HUD, mouse aiming and tutorial anchors (see view.js).
  const projection = {
    worldToScreen(x, y, h = 0) {
      scratch.set(x, h, y).applyMatrix4(camera.matrixWorldInverse); // camera looks along -z
      const depth = -scratch.z;
      const scale = (Config.CANVAS_HEIGHT / 2) / Math.tan(fov / 2);
      // Behind the camera: far outside the picture on the side it is to be found.
      const perMeter = depth > MIN_DEPTH ? scale / depth : scale / MIN_DEPTH;
      return { x: Config.CANVAS_WIDTH / 2 + scratch.x * perMeter, y: Config.CANVAS_HEIGHT / 2 - scratch.y * perMeter };
    },
    /** The point on the grass under a canvas pixel. */
    screenToWorld(px, py) {
      scratch.set(px / Config.CANVAS_WIDTH * 2 - 1, 1 - py / Config.CANVAS_HEIGHT * 2, 0.5).unproject(camera);
      const dx = scratch.x - camera.position.x;
      const dz = scratch.z - camera.position.z;
      // A ray at or above the horizon never meets the grass: treat it as pointing far away.
      const dy = Math.min(scratch.y - camera.position.y, -1e-4);
      const t = -camera.position.y / dy;
      return { x: camera.position.x + dx * t, y: camera.position.z + dz * t };
    },
    pxPerMeterAt(x, y) {
      if (!started) return 1;
      return (Config.CANVAS_HEIGHT / 2) / (Math.tan(fov / 2) * Math.max(1, depthAt(towardCamera(x, y))));
    },
    // The middle of the pitch is drawn larger here than in the top-down view;
    // HUD_SCALE keeps the labels sized after it from growing along.
    refScale() {
      return started ? HUD_SCALE * (Config.CANVAS_HEIGHT / 2) / (Math.tan(fov / 2) * depthAt(0)) : 1;
    },
    /** Turn of the camera around the pitch as drawn right now (rad, 0 = near sideline). */
    yaw() { return yaw; },
  };

  /** Start afresh where the play is with the next update instead of gliding there. */
  function reset() {
    started = false;
  }

  return { camera, update, reset, projection };
}
