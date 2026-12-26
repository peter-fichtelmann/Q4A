// Background music of the main lobby, the tutorial room and the game room (before the match), with a
// button to switch it off, which this browser remembers. The next page goes on where the last one
// stopped. The game page has its own sounds (js_game-client/audio.js). Classic script.

(function () {
    // The game's settings menu embeds the room page: the game is heard there.
    if (new URLSearchParams(window.location.search).get('ingame') === '1' || window.top !== window) return;

    const TRACK = '/client/assets/music/Inspired.mp3';
    const VOLUME = 0.3;
    const OFF_STORAGE_KEY = 'q4a_room_music';
    const POSITION_STORAGE_KEY = 'q4a_room_music_position';
    const MASTER_VOLUME_STORAGE_KEY = 'q4a_master_volume'; // slider in the game's settings, see audio.js
    // Browsers refuse to start audio before the user has interacted with the page.
    const GESTURE_EVENTS = ['pointerdown', 'touchend', 'click', 'keydown'];

    function read(storage, key) {
        try { return window[storage].getItem(key); } catch (e) { return null; }
    }
    function write(storage, key, value) {
        try { window[storage].setItem(key, value); } catch (e) { /* ignore */ }
    }

    let isOn = read('localStorage', OFF_STORAGE_KEY) !== 'off';
    let music = null; // created when it is first needed, so that nobody loads it with the music off

    function createMusic() {
        const element = new Audio(TRACK);
        element.loop = true;
        const masterVolume = parseFloat(read('localStorage', MASTER_VOLUME_STORAGE_KEY));
        element.volume = VOLUME * (Number.isFinite(masterVolume) ? Math.min(1, Math.max(0, masterVolume)) : 1);
        const position = parseFloat(read('sessionStorage', POSITION_STORAGE_KEY));
        if (position > 0) element.currentTime = position;
        return element;
    }

    /** Play or pause as wanted. A page in the background is silent. */
    function update() {
        if (isOn && !document.hidden) {
            if (!music) music = createMusic();
            if (music.paused) music.play().catch(() => {}); // blocked: the next gesture tries again
        } else if (music) {
            music.pause();
        }
    }

    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'music-button';

    function updateButton() {
        button.textContent = isOn ? '🔊' : '🔇';
        I18N.mark(button, isOn
            ? { title: 'Turn the music off', 'aria-label': 'Turn the music off' }
            : { title: 'Turn the music on', 'aria-label': 'Turn the music on' });
    }

    button.addEventListener('click', () => {
        isOn = !isOn;
        write('localStorage', OFF_STORAGE_KEY, isOn ? 'on' : 'off');
        updateButton();
        update();
    });
    updateButton();
    document.body.appendChild(button);

    // Not for the button itself: switching the music off must not start it first.
    const onGesture = (event) => { if (!button.contains(event.target)) update(); };
    for (const name of GESTURE_EVENTS) window.addEventListener(name, onGesture, true);
    document.addEventListener('visibilitychange', update);
    window.addEventListener('pageshow', update); // also when the browser goes back to this page
    window.addEventListener('pagehide', () => {
        if (!music) return;
        write('sessionStorage', POSITION_STORAGE_KEY, String(music.currentTime));
        music.pause();
    });
    update();
})();
