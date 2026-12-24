// Sizes the client draws with. CANVAS_* are pixels, set by viewport.js to fit the window.
// Everything else is a stand-in until the server's initial_state brings the real values
// from config.py (network.js); lengths are metres. HOOP_RADIUS is the full inner width of
// a hoop, not half of it: the server sends its radius doubled.
export const Config = {
  CANVAS_WIDTH: 1280,
  CANVAS_HEIGHT: 720,
  PITCH_LENGTH: 60,
  PITCH_WIDTH: 33,
  KEEPER_ZONE_X: 19,
  HOOP_RADIUS: 0.86,
  HOOP_THICKNESS: 0.1,
  PLAYER_RADIUS: 1.6,
  VOLLEYBALL_RADIUS: 0.1,
  DODGEBALL_RADIUS: 0.1,
  // m per game second: a slower free dodgeball cannot beat anybody
  DODGEBALL_DEAD_VELOCITY_THRESHOLD: 4 / 3,
  // share of its speed a free ball loses per game second
  BALL_DEACCELERATION_RATE: 0.45 / 3,
  FLAG_RUNNER_RADIUS: 0.4,
  // Game seconds per real second. This default matches config.py's
  // GAME_TIME_TO_REAL_TIME_RATIO in case a client ever renders before initial_state arrives.
  GAME_TIME_TO_REAL_TIME_RATIO: 3,
  // PLAYER_MAX_SPEED: 3,
  // PLAYER_MIN_DIR: 0.2,
};