// Small helpers of the game page: button wiring, URL parameters, screen size.

// Wire a floating button so it also works while another finger is on the pitch.
//
// Browsers only synthesise mouse/click events for the *primary* touch point, so
// while the joystick finger is down a second finger tapping a button produces
// touch events but never a click, and the button looks dead. Acting on
// touchstart fixes that; preventDefault there suppresses the compatibility
// click, and the timestamp guard catches the browsers that fire it anyway.
export function onActivate(button, handler) {
  let lastTouch = 0;
  button.addEventListener('touchstart', (e) => {
    e.preventDefault();
    lastTouch = Date.now();
    handler(e);
  }, { passive: false });
  button.addEventListener('click', (e) => {
    e.preventDefault();
    if (Date.now() - lastTouch < 700) return;
    handler(e);
  });
}

/** A parameter of the page's URL, or null. */
export function getQueryParam(param) {
  const params = new URLSearchParams(window.location.search);
  return params.get(param);
}

/**
 * Window size relative to one that shows the whole pitch well (25 x 15 cm, assuming
 * 120 px per inch); the smaller of width and height counts. Below 1 the top-down view
 * follows the player instead (viewport.js).
 */
export function screenTooSmallRatio() {
  const dpi = 120;
  const cmPerInch = 2.54;
  const pixelsPerCm = dpi / cmPerInch;
  const screenWidthCm = window.innerWidth / pixelsPerCm;
  const screenHeightCm = window.innerHeight / pixelsPerCm;
  const goodScreenWidthCm = 25;
  const goodScreenHeightCm = 15;
  const tooSmallRatio = Math.min(
    screenWidthCm / goodScreenWidthCm,
    screenHeightCm / goodScreenHeightCm,
  );
  return tooSmallRatio;
}