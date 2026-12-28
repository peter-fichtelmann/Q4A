// Tutorial room page (tutorial.html): Donatella introduces quadball and itself, and the
// trainee picks a part of the tutorial, which gets a private room on the server.

import { saveState } from './engine.js';
import { BEGINNER, PARTS } from './parts.js';
import { avatarEl, QUIPS } from './donatella.js';
import { hush, say, voiceButton } from './donatella_voice.js';

const TRAINEE_SLOT = 'team_a_chaser_1';

// The status line on screen, { message, type, part }, to redraw it in another language.
let currentStatus = null;

/** Show a status line; {part} in the English `message` becomes the name of that part. */
function updateStatus(message, type = 'info', part = null) {
    currentStatus = { message, type, part };
    renderStatus();
}

function renderStatus() {
    if (!currentStatus) return;
    const { message, type, part } = currentStatus;
    const status = document.getElementById('status');
    status.textContent = I18N.t(message, { part: part ? I18N.t(PARTS[part].label) : '' });
    status.className = `status ${type}`;
}

function setPartsDisabled(disabled) {
    document.querySelectorAll('.tutorial-part').forEach((button) => { button.disabled = disabled; });
}

function startPart(partId) {
    setPartsDisabled(true);
    createRoom(partId);
}

/** Create a private tutorial room and go to the page where the part begins. */
function createRoom(partId) {
    const { page, sections } = PARTS[partId];
    updateStatus('Summoning Coach Donatella…');
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const socket = new WebSocket(`${protocol}//${window.location.host}/ws/lobby`);
    let ids = null;

    function send(message) {
        socket.send(JSON.stringify({ ...message, ...ids }));
    }

    function open(url) {
        saveState({ active: true, part: partId, section: sections[0], step: 0 });
        window.location.href = url;
    }

    function fail() {
        setPartsDisabled(false);
        updateStatus('Could not start the tutorial. Please try again.', 'error');
        socket.close();
    }

    socket.onopen = () => send({ type: 'create_tutorial_room' });
    socket.onerror = fail;
    socket.onmessage = (event) => {
        const message = JSON.parse(event.data);
        if (message.type === 'room_created') {
            PlayerToken.remember(message.player_id, message.player_token);
            ids = { room_id: message.room_id, player_id: message.player_id };
            if (page === 'game') {
                // What the trainee does in the game room otherwise.
                send({ type: 'set_room_slot', target_slot: TRAINEE_SLOT });
                send({ type: 'start_game' });
                return;
            }
            const params = new URLSearchParams({ ...ids, creator: '1' });
            if (partId === BEGINNER) params.set('tutorial', '1');
            open(`/room?${params.toString()}`);
        } else if (message.type === 'start_successful') {
            open(`/game?${new URLSearchParams({ room: ids.room_id, player: ids.player_id }).toString()}`);
        } else if (message.type === 'update_failed' || message.type === 'start_failed') {
            fail();
        }
    };
}

function showFinished(partId) {
    updateStatus('Finished: {part}. Which part is next?', 'success', partId);
}

/** Donatella and the speech bubble that greets everybody who enters the tutorial room. */
function renderIntroduction() {
    const bubble = document.createElement('div');
    bubble.className = 'tutorial-intro-bubble';
    const lines = [
        { className: 'tut-quip', text: QUIPS.meow },
        { className: 'tut-text', text: "I'm Donatella — lynx, mascot, legend.\nAnd you, trainee, are my next champion." },
        { className: 'tut-text', text: 'Quadball is a fast-paced team sport.\nWith 4 balls and 4 different positions it will never be the same.' },
    ];
    for (const { className, text } of lines) {
        const line = document.createElement('p');
        line.className = className;
        I18N.mark(line, { text });
        bubble.appendChild(line);
    }
    bubble.appendChild(voiceButton({ withLabel: true }));
    const greet = () => say((t) => ({ quip: t(QUIPS.meow), text: lines.slice(1).map(({ text }) => t(text)) }), { happy: true });
    document.addEventListener('language-changed', () => { hush(); greet(); });
    greet();
    document.getElementById('tutorialIntro').append(avatarEl(), bubble);
}

function renderParts() {
    const container = document.getElementById('tutorialParts');
    for (const [partId, part] of Object.entries(PARTS)) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'tutorial-part';
        button.dataset.part = partId;
        const label = document.createElement('span');
        label.className = 'tutorial-part-label';
        I18N.mark(label, { text: part.label });
        const text = document.createElement('span');
        text.className = 'tutorial-part-text';
        I18N.mark(text, { text: part.text });
        button.append(label, text);
        button.addEventListener('click', () => startPart(partId));
        container.appendChild(button);
    }
}

document.addEventListener('language-changed', renderStatus);
// Back from the game to a page the browser kept as it was: its buttons are still disabled.
window.addEventListener('pageshow', (event) => { if (event.persisted) window.location.reload(); });

renderIntroduction();
renderParts();
// returnToTutorialRoom() (engine.js) tells which part was just finished
const finished = new URLSearchParams(window.location.search).get('finished');
if (finished) {
    window.history.replaceState(null, '', '/tutorial');
    if (Object.prototype.hasOwnProperty.call(PARTS, finished)) showFinished(finished);
}
