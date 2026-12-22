# three.js (vendored)

Version **0.185.0** (r185), MIT licensed (see `LICENSE`). Used only by the broadcast view
(`client/js_game-client/broadcast/`), which imports it through `broadcast/three.js`.

- `three.module.min.js` – the WebGL build; it imports `./three.core.min.js`, so keep both together.
- Source: `https://cdn.jsdelivr.net/npm/three@0.185.0/build/`

0.185.0 is the last release that ships minified builds; from 0.186.0 the package only has the
unminified `three.module.js` + `three.core.js` (about 2.2 MB instead of 0.75 MB). There is no build
step in this project, so updating means downloading the two files of a newer release (and
minifying them yourself if it no longer ships `.min.js`).
