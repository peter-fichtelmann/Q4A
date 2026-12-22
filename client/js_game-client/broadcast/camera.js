// The broadcast camera: high up behind the near sideline (the y = PITCH_WIDTH one), looking
// across the pitch, like the main camera of a TV match.
//
// It only ever slides along the pitch (x) and tilts up and down. It never turns sideways,
// so right on screen is always +x and up on screen is always -y, exactly as in the top-down
// view: steering with keys or the joystick works the same in both views.

import * as THREE from './three.js';
import { Config } from '../config.js';
import { State } from '../state.js';
import { isVolleyball } from '../palette.js';

// --- Tuning -------------------------------------------------------------------------------
const CAMERA_HEIGHT = 22;        // m above the grass
const CAMERA_BACK = 20;          // m behind the near sideline
// Picture kept free beyond the far sideline (heads, hoops and names stick up there) and
// in front of the near one, in degrees of the vertical field of view.
const MARGIN_FAR_DEG = 4.5;
const MARGIN_NEAR_DEG = 2.5;
const FOLLOW_RATE = 3.0;         // 1/s, how quickly the camera catches up with what it follows
const PLAYER_WEIGHT = 0.65;      // focus between the steered player (1) and the volleyball (0)
const PLAYER_KEEP_INSIDE = 0.72; // the steered player stays within this share of the half picture width
// Zoomed in on a small screen there is little picture to share: stay close to the steered player.
const ZOOMED_PLAYER_WEIGHT = 0.9;
const ZOOMED_PLAYER_KEEP_INSIDE = 0.4;
const END_LINE_MARGIN = 6;       // m of surroundings shown beyond an end line at most
const HUD_SCALE = 0.75;          // HUD label size relative to the picture scale at mid-pitch
// ------------------------------------------------------------------------------------------

const DEG = Math.PI / 180;

function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

function positionOf(entity) {
  return entity.position || entity.pos || entity;
}

export function createCameraRig() {
  const camera = new THREE.PerspectiveCamera(32, 16 / 9, 1, 600);
  const scratch = new THREE.Vector3();
  let focusX = null;   // pitch x the camera stands at
  let pitch = null;    // rad the camera looks down from the horizon
  let fov = 32 * DEG;  // vertical field of view, rad

  /** Half the width of the picture (m) at a pitch position's depth. */
  function halfWidthAt(y) {
    const depth = CAMERA_HEIGHT * Math.sin(pitch) + (Config.PITCH_WIDTH + CAMERA_BACK - y) * Math.cos(pitch);
    return depth * Math.tan(fov / 2) * camera.aspect;
  }

  function update(gs, dt, aspect) {
    const width = Config.PITCH_WIDTH;
    const length = Config.PITCH_LENGTH;
    const me = (State.localPlayerId && gs.players) ? gs.players[State.localPlayerId] : null;
    let ball = null;
    for (const candidate of Object.values(gs.balls || {})) {
      if (isVolleyball(candidate)) { ball = candidate; break; }
    }

    // Tilt and zoom: by default the whole width of the pitch, from sideline to sideline.
    const nearAngle = Math.atan2(CAMERA_HEIGHT, CAMERA_BACK) + MARGIN_NEAR_DEG * DEG;
    const farAngle = Math.atan2(CAMERA_HEIGHT, CAMERA_BACK + width) - MARGIN_FAR_DEG * DEG;
    let wantedFov = nearAngle - farAngle;
    let wantedPitch = (nearAngle + farAngle) / 2;
    // On a small screen the top-down view shows only part of the pitch around the steered
    // player (viewport.js); here the camera zooms in by the same share and tilts after them.
    const zoomed = !!(State.viewport.enabled && me);
    if (zoomed) {
      const share = clamp(State.viewport.worldWidth / length, 0.5, 1);
      wantedFov *= share;
      const toPlayer = Math.atan2(CAMERA_HEIGHT, width + CAMERA_BACK - positionOf(me).y);
      wantedPitch = clamp(toPlayer, farAngle + wantedFov / 2, nearAngle - wantedFov / 2);
    }
    const first = focusX === null;
    const blend = first ? 1 : 1 - Math.exp(-FOLLOW_RATE * dt);
    fov = first ? wantedFov : fov + (wantedFov - fov) * blend;
    pitch = first ? wantedPitch : pitch + (wantedPitch - pitch) * blend;
    camera.fov = fov / DEG;
    camera.aspect = aspect;

    // Slide along the pitch: between the steered player and the volleyball.
    let wantedX = length / 2;
    const playerWeight = zoomed ? ZOOMED_PLAYER_WEIGHT : PLAYER_WEIGHT;
    if (me && ball) wantedX = positionOf(me).x * playerWeight + positionOf(ball).x * (1 - playerWeight);
    else if (me) wantedX = positionOf(me).x;
    else if (ball) wantedX = positionOf(ball).x;
    // No further toward an end line than it takes to show it ...
    const reach = halfWidthAt(width / 2) - END_LINE_MARGIN;
    wantedX = reach >= length / 2 ? length / 2 : clamp(wantedX, reach, length - reach);
    // ... but the steered player is never left out of the picture.
    if (me) {
      const keep = halfWidthAt(positionOf(me).y) * (zoomed ? ZOOMED_PLAYER_KEEP_INSIDE : PLAYER_KEEP_INSIDE);
      wantedX = clamp(wantedX, positionOf(me).x - keep, positionOf(me).x + keep);
    }
    focusX = first ? wantedX : focusX + (wantedX - focusX) * blend;

    camera.position.set(focusX, CAMERA_HEIGHT, width + CAMERA_BACK);
    camera.rotation.set(-pitch, 0, 0);
    camera.updateProjectionMatrix();
    camera.updateMatrixWorld(true);
  }

  // Pitch <-> canvas pixels for the HUD, mouse aiming and tutorial anchors (see view.js).
  const projection = {
    worldToScreen(x, y, height = 0) {
      scratch.set(x, height, y).project(camera);
      return { x: (scratch.x + 1) / 2 * Config.CANVAS_WIDTH, y: (1 - scratch.y) / 2 * Config.CANVAS_HEIGHT };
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
      if (pitch === null) return 1;
      const depth = CAMERA_HEIGHT * Math.sin(pitch) + (Config.PITCH_WIDTH + CAMERA_BACK - y) * Math.cos(pitch);
      return (Config.CANVAS_HEIGHT / 2) / (Math.tan(fov / 2) * Math.max(1, depth));
    },
    // The middle of the pitch is drawn larger here than in the top-down view;
    // HUD_SCALE keeps the labels sized after it from growing along.
    refScale() {
      return HUD_SCALE * projection.pxPerMeterAt(0, Config.PITCH_WIDTH / 2);
    },
  };

  return { camera, update, projection };
}
