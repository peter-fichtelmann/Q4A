// Gamepads, in the button order of the browsers' "standard" mapping (named here as on an Xbox pad).
// Read by input.js every 50 ms; the buttons do the same as the keys.

const DEAD_ZONE = 0.2;
const BUTTONS = { a: 0, x: 2, y: 3, lb: 4, rb: 5, start: 9 };

// Buttons held down at the last reading.
let held = {};

/**
 * The first gamepad with the standard mapping: { x, y, pressed, released }, null without one.
 * x, y: left stick, 0 inside the dead zone, at most length 1; pressed, released: names of the
 * buttons that changed since the last reading. A pad that is unplugged releases its buttons once.
 */
export function readGamepad() {
  const pads = navigator.getGamepads ? [...navigator.getGamepads()] : [];
  const pad = pads.find((candidate) => candidate && candidate.connected && candidate.mapping === 'standard');
  if (!pad) {
    const released = Object.keys(held).filter((name) => held[name]);
    held = {};
    return released.length > 0 ? { x: 0, y: 0, pressed: [], released } : null;
  }
  const now = {};
  for (const [name, index] of Object.entries(BUTTONS)) now[name] = Boolean(pad.buttons[index] && pad.buttons[index].pressed);
  const pressed = Object.keys(now).filter((name) => now[name] && !held[name]);
  const released = Object.keys(now).filter((name) => !now[name] && held[name]);
  held = now;
  let [x, y] = pad.axes;
  const length = Math.hypot(x, y);
  // full input a little before the edge, which worn sticks do not reach
  const strength = length <= DEAD_ZONE ? 0 : Math.min(1, (length - DEAD_ZONE) / (0.95 - DEAD_ZONE));
  x = strength > 0 ? (x / length) * strength : 0;
  y = strength > 0 ? (y / length) * strength : 0;
  return { x, y, pressed, released };
}
