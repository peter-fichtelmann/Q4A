// The column of floating buttons at the right edge: their look, their order and their places.
// The modules of the buttons create them and call placeButtons afterwards. The icons of the
// tactics (tactics.js) stand at the bottom of the same edge and place themselves.

const TOP = 10;              // px
const STEP = 48;
const RIGHT = 10;
const SECOND_RIGHT = 62;
const LOW_SCREEN = 480;      // px; below this height the switch buttons get a second column

// From top to bottom.
const MAIN_IDS = ['settingsButton', 'muteButton', 'fullscreenButton', 'viewToggleButton', 'viewTurnButton'];
const SWITCH_IDS = ['switchSamePositionButton', 'switchNextPositionButton'];

/** The common look, in a fixed box so that the buttons line up. `top` is in px. */
export function buttonStyle(top = TOP) {
  return 'position: fixed; top: ' + top + 'px; right: ' + RIGHT + 'px; z-index: 1000; '
    + 'width: 44px; height: 40px; display: flex; align-items: center; justify-content: center; '
    + 'background: rgba(0,0,0,0.7); color: white; border: 2px solid rgba(255,255,255,0.3); '
    + 'border-radius: 8px; padding: 0; font-size: 18px; cursor: pointer; font-family: monospace; '
    + 'transition: all 0.3s ease; user-select: none; touch-action: manipulation;';
}

function placeColumn(ids, right) {
  const buttons = ids.map((id) => document.getElementById(id)).filter((btn) => btn && btn.style.display !== 'none');
  buttons.forEach((btn, i) => {
    btn.style.top = `${TOP + i * STEP}px`;
    btn.style.right = `${right}px`;
  });
}

/** Stack the buttons that exist and show, without gaps; call it after creating, showing or hiding one. */
export function placeButtons() {
  if (window.innerHeight < LOW_SCREEN) {
    placeColumn(MAIN_IDS, RIGHT);
    placeColumn(SWITCH_IDS, SECOND_RIGHT);
  } else {
    placeColumn([...MAIN_IDS, ...SWITCH_IDS], RIGHT);
  }
}

window.addEventListener('resize', placeButtons);
