// The one mutable state object shared by all modules of the game page.

export const State = {
  gameSocket: null,
  // The game state as received last (see network.js); null until the server sent the first one.
  gameState: null,
  ballVelocities: {},
  canvas: null,
  ctx: null,
  // WebGL canvas of the broadcast view, under `canvas`; hidden in the top-down view.
  canvas3d: null,
  // mode: 'topdown' | 'broadcast' | 'player' - the picture drawn right now (see view.js).
  // yaw, elevation: where the user turned the broadcast camera to (rad; elevation null = default).
  // turning: the pitch position under the mouse while the camera is being turned (steering holds it).
  // focus: () => {x, y}|null, what the camera follows beside the steered player instead of the
  // volleyball (tutorial steps about something else).
  // lookYaw, lookTilt: where the user turned the player camera to, off its own direction (rad).
  // faceBall: asks the player camera once to turn to the volleyball.
  // followId: the player whose eyes the player camera looks through (followed_player.js).
  // allInTutorial: the tutorial explains the cameras, so the player camera is available there too.
  // replaying: the slow motion replay of a flag catch or of the last goal is playing (match_replay.js).
  view: { mode: 'topdown', yaw: 0, elevation: null, turning: null, focus: null, lookYaw: 0, lookTilt: 0, faceBall: false, followId: null, allInTutorial: false, replaying: false },
  // The game state exactly as drawn last (positions predicted and smoothed).
  renderState: null,
  // The entity we currently steer. Starts as the connection's own player and
  // follows player switches, so rendering, camera and input all track it.
  localPlayerId: null,
  // The player id the game socket is bound to; never changes.
  connectionPlayerId: null,
  roomId: null,
  playersOrder: null,
  ballsOrder: null,
  // tickSeconds: game seconds per server tick. lastUpdateAtMs: performance.now() of the last state.
  // updateSeq: number of states received so far.
  network: { tickSeconds: 0, lastUpdateAtMs: 0, updateSeq: 0 },
  // Game paused for everybody (someone has the settings menu open).
  paused: false,
  pausedAtMs: 0,
  isTutorial: false,
  // The game can be watched in the replay room once it is over.
  hasReplay: false,
  // Somebody of this game waits in the room of a rematch.
  rematchAvailable: false,
  // In the replay room (client/replay/), else null: what the picture needs to know of the recording that
  // is played. dt: seconds of play since the last picture, >= 0; reversed: they ran backwards;
  // leadIn: after a jump, the states of the ticks just before the one shown, else null.
  playback: null,
  // Pixels at the bottom of the window that the canvases leave free (controls of the replay room).
  bottomInset: 0,
  // The latest `startup` message while the players line up before the game (startup.js), else null.
  startup: null,
  // Display names of team 0 and team 1, set in the room lobby.
  teamNames: ['Team A', 'Team B'],
  // The latest `tactics` message (tactics.js): defence tactic and moves of the own team. Kept while spectating, null before the first.
  tactics: null,
  // Entity id -> name of the human steering it; drawn above the player when showNames is on.
  humanNames: {},
  // Entity id -> { key, appearance } for its look in the 3D views, see lookSeed() and createLook() in
  // broadcast/faces.js. `appearance` is what was set in the room lobby, or null.
  looks: {},
  showNames: true,
  // Mouse position in canvas pixels, beyond the canvas too (negative or larger than it); null until the mouse moves.
  mousePos: null,
  // Charged throw of the steered player: bars filled so far (one per server tick) out of fullTicks
  // (set by the server). endedTicks, endedAt: bars and time (performance.now() ms) of the last throw.
  // pressed: the throw action (space, mouse button, right-side touch) is held down.
  throwCharge: { ticks: 0, fullTicks: 10, pressed: false, touchId: null, endedTicks: 0, endedAt: null },
  isTouchDevice: false,
  // A gamepad was used last: the mouse does not steer until it is moved again.
  usesGamepad: false,
  fullscreen: { isFullscreen: false, attempted: false, button: null },
  playerSwitch: { buttons: {}, forbiddenTimers: {} },
  viewport: { enabled: false, centerX: 0, centerY: 0, worldWidth: 30, worldHeight: 16.5, offsetX: 0, offsetY: 0 },
  joystick: { active: false, centerX: 0, centerY: 0, currentX: 0, currentY: 0, maxRadius: 40, baseRadius: 32, knobRadius: 12, deadZone: 4, touchId: null, fadeTimer: null, opacity: 0.7 },
  debug: { enabled: false, stateUpdateCounter: 0, lastPositions: {}, LOG_EVERY_N: 10, POS_EPSILON: 0.05 },
};

// Initialize debug from query string
const params = new URLSearchParams(window.location.search);
State.debug.enabled = params.get('debug') === '1' || params.get('debug') === 'true';