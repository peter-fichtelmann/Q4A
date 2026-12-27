// Popup of the game room to edit how a player looks in the 3D views: the head in 3D, a slider for
// every feature and swatches for colours and hairstyles. The features, their ranges and the choices
// come from js_game-client/broadcast/faces.js, which also draws the heads in the game.
// room_client.js loads this module (and three.js with it) when a popup is first opened.
import * as THREE from './js_game-client/broadcast/three.js';
import { FEATURES, CHOICES, HEAD_SCALE, HEIGHT, createHead, createLook, heightOf, lookSeed } from './js_game-client/broadcast/faces.js';

const GROUP_LABELS = {
  body: 'Body', head: 'Head', eyes: 'Eyes', brows: 'Eyebrows', nose: 'Nose', ears: 'Ears', mouth: 'Mouth',
  beard: 'Beard', glasses: 'Glasses',
};
const FEATURE_LABELS = {
  height: 'Body height',
  faceWidth: 'Width', faceLength: 'Length', jaw: 'Jaw width', chin: 'Chin', cheeks: 'Cheeks',
  eyeX: 'Distance', eyeY: 'Position', eyeWidth: 'Width', eyeLength: 'Height', lid: 'Openness', eyeTilt: 'Tilt',
  browStart: 'Distance', browY: 'Position', browLength: 'Length', browThickness: 'Thickness',
  browArch: 'Arch', browPeak: 'Highest point', browTilt: 'Tilt', browUneven: 'Unevenness',
  noseWidth: 'Width', noseLength: 'Length', noseDepth: 'Depth',
  earWidth: 'Width', earLength: 'Length', earOut: 'Sticking out',
  mouthWidth: 'Width', mouthY: 'Position', mouthRise: 'Smile', lips: 'Lip thickness',
  beardLength: 'Length', glassesWidth: 'Width', glassesHeight: 'Height',
};
const CHOICE_LABELS = {
  skin: 'Skin colour', style: 'Hairstyle', hair: 'Hair colour', brows: 'Eyebrow colour', iris: 'Eye colour',
  beard: 'Beard', beardColour: 'Beard colour', glasses: 'Shape', frame: 'Frame colour',
};
const OPTION_LABELS = {
  short: 'Short', curly: 'Curly', bob: 'Bob', bun: 'Bun', bald: 'Bald', buzz: 'Buzz cut', pixie: 'Pixie',
  ponytail: 'Ponytail', braid: 'French braid', pigtails: 'Pigtails',
  shaven: 'Clean-shaven', full: 'Full beard', goatee: 'Goatee', moustache: 'Moustache', stubble: 'Stubble',
  none: 'None', round: 'Round', square: 'Square',
};
// Group whose sliders a choice stands above.
const CHOICES_OF_GROUP = {
  head: ['skin', 'style', 'hair'], eyes: ['iris'], brows: ['brows'], beard: ['beard', 'beardColour'],
  glasses: ['glasses', 'frame'],
};

const START_TURN = 0.35; // rad
const TURN_PER_PIXEL = 0.012;
const SLIDER_STEP = 0.01;
const HEIGHT_STEP = 1 / HEIGHT.range; // 1 cm

const t = (text) => window.I18N.t(text);

function element(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text) el.textContent = text;
  return el;
}

/** The head on its shoulders: { canvas, start(colours), show(look), stop() }. Dragging turns it. */
function createPreview() {
  const canvas = element('canvas', 'appearance-canvas');
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  const scene = new THREE.Scene();
  scene.background = new THREE.Color('#5d9149');
  scene.add(new THREE.HemisphereLight(0xdfeeff, 0x3d5a2a, 1.4)); // as in the game
  const sun = new THREE.DirectionalLight(0xfff3dd, 2.2);
  sun.position.set(-2, 4, 5);
  scene.add(sun);
  const camera = new THREE.PerspectiveCamera(20, 1, 0.1, 10);
  camera.position.set(0, 0, 1.75);

  const bust = new THREE.Group();
  const head = createHead(1);
  const bandMaterial = new THREE.MeshLambertMaterial();
  const skinMaterial = new THREE.MeshLambertMaterial();
  const jerseyMaterial = new THREE.MeshLambertMaterial();
  head.band.material = bandMaterial;
  const neck = new THREE.Mesh(new THREE.CylinderGeometry(0.066, 0.078, 0.16, 20), skinMaterial);
  neck.position.y = -1.28 * HEAD_SCALE;
  const torso = new THREE.Mesh(new THREE.CapsuleGeometry(0.17, 0.26, 8, 24), jerseyMaterial);
  torso.scale.set(1.3, 1, 0.82);
  torso.position.y = -0.485;
  bust.add(head.group, neck, torso);
  scene.add(bust);

  let frame = null;
  function draw(now) {
    frame = requestAnimationFrame(draw);
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    if (!width || !height) return;
    const ratio = Math.min(2, window.devicePixelRatio || 1);
    if (canvas.width !== Math.floor(width * ratio) || canvas.height !== Math.floor(height * ratio)) {
      renderer.setPixelRatio(ratio);
      renderer.setSize(width, height, false);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
    }
    head.blink(now / 1000);
    renderer.render(scene, camera);
  }

  let dragX = null;
  canvas.addEventListener('pointerdown', (event) => { dragX = event.clientX; canvas.setPointerCapture(event.pointerId); });
  canvas.addEventListener('pointermove', (event) => {
    if (dragX === null) return;
    bust.rotation.y += (event.clientX - dragX) * TURN_PER_PIXEL;
    dragX = event.clientX;
  });
  for (const type of ['pointerup', 'pointercancel']) canvas.addEventListener(type, () => { dragX = null; });

  return {
    canvas,
    start({ band, jersey }) {
      bandMaterial.color.set(band);
      jerseyMaterial.color.set(jersey);
      bust.rotation.y = START_TURN;
      if (frame === null) frame = requestAnimationFrame(draw);
    },
    show(look) {
      head.setLook(look);
      skinMaterial.color.set(look.skin);
    },
    stop() {
      cancelAnimationFrame(frame);
      frame = null;
    },
  };
}

let preview = null; // one WebGL context for all popups of the page
let close = null; // closes the open popup

/**
 * Open the popup. `player`: { roomId, key, appearance } as in lookSeed() and createLook();
 * `colours`: { band, jersey }; `title`: translated. `onSave(appearance)` gets the edited look, null
 * for the random one the player has without editing.
 */
export function openAppearanceEditor({ player, colours, title, onSave }) {
  if (close) close();
  if (!preview) preview = createPreview();
  const opener = document.activeElement;
  const original = () => createLook(lookSeed(player.roomId, player.key));
  let look = createLook(lookSeed(player.roomId, player.key), player.appearance);
  let edited = !!player.appearance;
  let drawing = null;

  function refresh() {
    // At most once per picture: a dragged slider fires more often.
    if (drawing === null) drawing = requestAnimationFrame(() => { drawing = null; preview.show(look); });
  }

  const backdrop = element('div', 'room-settings-backdrop');
  const dialog = element('div', 'room-settings appearance-editor');
  dialog.setAttribute('role', 'dialog');
  dialog.setAttribute('aria-modal', 'true');
  dialog.setAttribute('aria-label', title);
  const heading = element('h2', '', title);
  const closeButton = element('button', 'room-settings-close', '×');
  closeButton.type = 'button';
  closeButton.setAttribute('aria-label', t('Close'));

  const side = element('div', 'appearance-side');
  const tools = element('div', 'appearance-tools');
  const randomButton = element('button', 'btn btn-secondary', t('Random'));
  const resetButton = element('button', 'btn btn-secondary', t('Reset'));
  resetButton.title = t('Back to the look this player has without editing');
  tools.append(randomButton, resetButton);
  side.append(preview.canvas, element('p', 'hint', t('Drag the picture to turn the head.')), tools);

  // --- Controls ---
  const controls = element('div', 'appearance-controls');
  const updaters = []; // put the values of `look` into the controls

  function addChoice(section, name) {
    const row = element('div', 'appearance-choice');
    row.setAttribute('role', 'group');
    row.setAttribute('aria-label', t(CHOICE_LABELS[name]));
    row.append(element('span', 'appearance-label', t(CHOICE_LABELS[name])));
    const options = element('div', 'appearance-options');
    const buttons = CHOICES[name].map((value, index) => {
      const isColour = value.startsWith('#');
      const button = element('button', isColour ? 'appearance-swatch' : 'appearance-option', isColour ? '' : t(OPTION_LABELS[value]));
      button.type = 'button';
      button.dataset.value = value;
      if (isColour) {
        button.style.background = value;
        button.setAttribute('aria-label', `${t(CHOICE_LABELS[name])} ${index + 1}`);
      }
      button.addEventListener('click', () => {
        look[name] = value;
        // Natural hair brings brows and beard along; they can still be changed afterwards.
        if (name === 'hair' && CHOICES.brows.includes(value)) look.brows = look.beardColour = value;
        edited = true;
        update();
      });
      return button;
    });
    options.append(...buttons);
    row.append(options);
    section.append(row);
    updaters.push(() => buttons.forEach((button) => {
      button.setAttribute('aria-pressed', button.dataset.value === look[name] ? 'true' : 'false');
    }));
  }

  /** `valueText(look)`: shown beside the slider, if given. */
  function addSlider(section, name, step = SLIDER_STEP, valueText = null) {
    const row = element('label', 'appearance-slider');
    const slider = element('input');
    slider.type = 'range';
    slider.min = -1;
    slider.max = 1;
    slider.step = step;
    slider.dataset.feature = name;
    slider.addEventListener('input', () => {
      look[name] = Number(slider.value);
      edited = true;
      showValue();
      refresh();
    });
    row.append(element('span', 'appearance-label', t(FEATURE_LABELS[name])), slider);
    const value = element('span', 'appearance-value');
    if (valueText) row.append(value);
    function showValue() {
      if (!valueText) return;
      value.textContent = valueText(look);
      slider.setAttribute('aria-valuetext', value.textContent);
    }
    section.append(row);
    updaters.push(() => { slider.value = look[name]; showValue(); });
  }

  const bodySection = element('section');
  bodySection.append(element('h3', '', t(GROUP_LABELS.body)));
  addSlider(bodySection, 'height', HEIGHT_STEP, (shown) => `${Math.round(heightOf(shown))} cm`);
  controls.append(bodySection);

  for (const [group, features] of Object.entries(FEATURES)) {
    const section = element('section');
    section.append(element('h3', '', t(GROUP_LABELS[group])));
    for (const name of CHOICES_OF_GROUP[group] || []) addChoice(section, name);
    for (const name of Object.keys(features)) addSlider(section, name);
    controls.append(section);
  }

  function update() {
    updaters.forEach((put) => put());
    refresh();
  }

  const actions = element('div', 'appearance-actions');
  const cancelButton = element('button', 'btn btn-secondary', t('Cancel'));
  const saveButton = element('button', 'btn btn-primary', t('Save'));
  saveButton.dataset.action = 'save';
  actions.append(cancelButton, saveButton);
  for (const button of [randomButton, resetButton, cancelButton, saveButton]) button.type = 'button';

  const body = element('div', 'appearance-body');
  body.append(side, controls);
  dialog.append(closeButton, heading, body, actions);
  backdrop.append(dialog);
  document.body.append(backdrop);

  function onKey(event) {
    if (event.key === 'Escape') { close(); return; }
    if (event.key !== 'Tab') return;
    // Keep the focus inside.
    const all = [...dialog.querySelectorAll('button, input')];
    const last = all[all.length - 1];
    if (event.shiftKey && document.activeElement === all[0]) { event.preventDefault(); last.focus(); }
    if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); all[0].focus(); }
  }

  close = () => {
    close = null;
    preview.stop();
    if (drawing !== null) cancelAnimationFrame(drawing);
    document.removeEventListener('keydown', onKey);
    backdrop.remove();
    if (opener && opener.isConnected) opener.focus();
  };

  randomButton.addEventListener('click', () => {
    look = createLook(Math.floor(Math.random() * 2 ** 32));
    edited = true;
    update();
  });
  resetButton.addEventListener('click', () => { look = original(); edited = false; update(); });
  // No closing by a click beside the popup: a slider dragged too far would end there.
  closeButton.addEventListener('click', () => close());
  cancelButton.addEventListener('click', () => close());
  saveButton.addEventListener('click', () => {
    const appearance = {};
    for (const [name, value] of Object.entries(look)) {
      appearance[name] = typeof value === 'number' ? Math.round(value * 1000) / 1000 : value;
    }
    onSave(edited ? appearance : null);
    close();
  });
  document.addEventListener('keydown', onKey);

  preview.show(look);
  preview.start(colours);
  updaters.forEach((put) => put());
  closeButton.focus();
}
