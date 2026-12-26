// Where the replay is and how it runs: position, speed, direction. Knows nothing of the page.

export const SPEEDS = [0.25, 0.5, 1, 2, 4, 8, 16];

/**
 * `lastFrame`: number of the last tick, `framesPerSecond`: ticks per real second at speed 1.
 * position: in ticks, with fractions; direction: 1 forward, -1 backward.
 */
export function createPlayback({ lastFrame, framesPerSecond }) {
  const playback = {
    position: 0,
    playing: false,
    direction: 1,
    speed: 1,
    held: false, // the slider is being dragged: the replay waits there
    jumped: true, // the position was changed other than by playing since the last advance()

    /** Play on for `seconds` real seconds. Returns { from, to, jumped, dt }; dt: seconds of play passed. */
    advance(seconds) {
      const from = playback.position;
      if (playback.playing && !playback.held) {
        const to = from + playback.direction * playback.speed * seconds * framesPerSecond;
        playback.position = Math.max(0, Math.min(lastFrame, to));
        if (to <= 0 && playback.direction < 0) playback.playing = false;
        if (to >= lastFrame && playback.direction > 0) playback.playing = false;
      }
      const { jumped } = playback;
      playback.jumped = false;
      return { from, to: playback.position, jumped, dt: Math.abs(playback.position - from) / framesPerSecond };
    },

    seek(position) {
      playback.position = Math.max(0, Math.min(lastFrame, position));
      playback.jumped = true;
    },

    skipSeconds(seconds) {
      playback.seek(playback.position + seconds * framesPerSecond);
    },

    /** Play in this direction, or pause if it does so already. At the end it starts over. */
    toggle(direction) {
      if (playback.playing && playback.direction === direction) { playback.playing = false; return; }
      if (direction > 0 && playback.position >= lastFrame) playback.seek(0);
      if (direction < 0 && playback.position <= 0) playback.seek(lastFrame);
      playback.direction = direction;
      playback.playing = true;
    },

    /** To the next faster (step 1) or slower (step -1) of the SPEEDS. */
    changeSpeed(step) {
      const index = SPEEDS.indexOf(playback.speed) + step;
      playback.speed = SPEEDS[Math.max(0, Math.min(SPEEDS.length - 1, index))];
    },
  };
  return playback;
}
