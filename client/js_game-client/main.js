// Entry point of the game page: registers the mouse, touch and keyboard listeners, opens the
// game connection and starts the draw loop and the input timer.

import { Config } from './config.js';
import { State } from './state.js';
import * as Viewport from './viewport.js';
import * as Fullscreen from './fullscreen.js';
import * as Network from './network.js';
import * as Input from './input.js';
import * as Rendering from './rendering.js';
import * as PlayerSwitch from './player_switch.js';
import * as Audio from './audio.js';
import * as View from './view.js';

function gameLoop(nowMs) { Rendering.renderGame(nowMs); requestAnimationFrame(gameLoop); }

/**
 * Set up the whole game page; runs once, on window load. Touch devices get the touch listeners
 * (left third: joystick, the rest: throw/tackle, double tap on the right 40%: fullscreen),
 * all others the mouse listeners.
 */
export function initializeCanvas() {
  State.canvas = document.getElementById('gameCanvas');
  State.ctx = State.canvas.getContext('2d');
  State.canvas3d = document.getElementById('gameCanvas3d');
  State.isTouchDevice = Input.detectTouchDevice();

  document.addEventListener('fullscreenchange', Fullscreen.updateState);
  document.addEventListener('webkitfullscreenchange', Fullscreen.updateState);
  document.addEventListener('msfullscreenchange', Fullscreen.updateState);
  document.addEventListener('mozfullscreenchange', Fullscreen.updateState);
  document.addEventListener('fullscreen-toggle', () => Fullscreen.toggle());
  document.addEventListener('view-toggle', () => View.toggleBroadcast());
  document.addEventListener('switch-player-same', () => PlayerSwitch.sendSwitch(PlayerSwitch.SAME_POSITION));
  document.addEventListener('switch-player-next', () => PlayerSwitch.sendSwitch(PlayerSwitch.NEXT_POSITION));

  if (State.isTouchDevice) {
    let tapCount = 0; let tapTimer = null;
    State.canvas.addEventListener('touchend', (e) => {
      const touch = e.changedTouches[0];
      const rect = State.canvas.getBoundingClientRect();
      const posX = touch.clientX - rect.left;
      if (posX > Config.CANVAS_WIDTH * 0.6) {
        tapCount++;
        if (tapCount === 1) { tapTimer = setTimeout(() => { tapCount = 0; }, 300); }
        else if (tapCount === 2) { clearTimeout(tapTimer); tapCount = 0; Fullscreen.toggle(); }
      }
    });
  }

  Viewport.resizeCanvasToFit();
  window.addEventListener('resize', () => { Viewport.resizeCanvasToFit(); });

  if (!State.isTouchDevice) {
    State.canvas.addEventListener('mousemove', (e) => {
      const rect = State.canvas.getBoundingClientRect();
      const px = e.clientX - rect.left; const py = e.clientY - rect.top;
      State.mousePos = { x: Math.max(0, Math.min(px, State.canvas.width)), y: Math.max(0, Math.min(py, State.canvas.height)) };
    });
    State.canvas.addEventListener('mouseleave', () => { State.mousePos = null; });
    // hold the mouse button to charge the throw; let go anywhere to throw
    State.canvas.addEventListener('mousedown', (e) => { if (e.button !== 0) return; e.preventDefault(); if (!State.paused) Network.sendThrowStart(); });
    window.addEventListener('mouseup', (e) => { if (e.button === 0) Network.sendThrowEnd(); });
    window.addEventListener('blur', () => Network.sendThrowEnd());

    // hold the right mouse button and drag to turn the broadcast camera
    let turnFrom = null;
    State.canvas.addEventListener('contextmenu', (e) => { if (View.isBroadcast()) e.preventDefault(); });
    State.canvas.addEventListener('mousedown', (e) => {
      if (e.button !== 2 || !View.isBroadcast()) return;
      e.preventDefault();
      turnFrom = { x: e.clientX, y: e.clientY };
      if (State.mousePos) State.view.turning = View.screenToWorld(State.mousePos.x, State.mousePos.y);
    });
    window.addEventListener('mousemove', (e) => {
      if (!turnFrom) return;
      View.turnCamera(e.clientX - turnFrom.x, e.clientY - turnFrom.y);
      turnFrom = { x: e.clientX, y: e.clientY };
    });
    const stopTurning = () => { if (turnFrom) { turnFrom = null; View.endTurn(); } };
    window.addEventListener('mouseup', (e) => { if (e.button === 2) stopTurning(); });
    window.addEventListener('blur', stopTurning);
  }

  if (State.isTouchDevice) {
    State.canvas.addEventListener('touchstart', (e) => {
      for (let i = 0; i < e.changedTouches.length; i++) {
        const touch = e.changedTouches[i];
        const rect = State.canvas.getBoundingClientRect();
        const pos = { x: touch.clientX - rect.left, y: touch.clientY - rect.top };
        let joystickStarted = false; let throwConducted = false;
        if (!joystickStarted && pos.x <= Config.CANVAS_WIDTH / 3) { Input.joystickStart(pos.x, pos.y, touch.identifier); joystickStarted = true; }
        // hold the touch to charge the throw; it leaves when this touch ends
        if (!throwConducted && pos.x > Config.CANVAS_WIDTH / 3 && !State.throwCharge.pressed) { Network.sendThrowStart(); State.throwCharge.touchId = touch.identifier; throwConducted = true; }
      }
    });
    State.canvas.addEventListener('touchmove', (e) => {
      e.preventDefault();
      for (let i = 0; i < e.changedTouches.length; i++) {
        const touch = e.changedTouches[i];
        if (State.joystick.active && touch.identifier === State.joystick.touchId) {
          const rect = State.canvas.getBoundingClientRect();
          const pos = { x: touch.clientX - rect.left, y: touch.clientY - rect.top };
          Input.joystickUpdate(pos.x, pos.y); break;
        }
      }
    });
    State.canvas.addEventListener('touchend', (e) => {
      e.preventDefault();
      for (let i = 0; i < e.changedTouches.length; i++) {
        const touch = e.changedTouches[i];
        if (State.throwCharge.pressed && touch.identifier === State.throwCharge.touchId) { State.throwCharge.touchId = null; Network.sendThrowEnd(); }
        if (State.joystick.active && touch.identifier === State.joystick.touchId) { Input.joystickEnd(); }
      }
    });
    State.canvas.addEventListener('touchcancel', (e) => {
      e.preventDefault();
      for (let i = 0; i < e.changedTouches.length; i++) {
        const touch = e.changedTouches[i];
        if (State.throwCharge.pressed && touch.identifier === State.throwCharge.touchId) { State.throwCharge.touchId = null; Network.sendThrowEnd(); }
        if (State.joystick.active && touch.identifier === State.joystick.touchId) { Input.joystickEnd(); }
      }
    });
  }

  Audio.unlockOnFirstGesture();
  Network.connectGame();
  gameLoop();
  setInterval(Input.update, 50);
}

// Global event listeners (keyboard)
window.addEventListener('keydown', Input.onKeyDown);
window.addEventListener('keyup', Input.onKeyUp);

// Optional: expose namespace for debugging
window.GameClient = { Config, State, View, Viewport, Fullscreen, Network, Input, Rendering, PlayerSwitch, Audio, initializeCanvas };

// Initialize on load
window.addEventListener('load', initializeCanvas);
