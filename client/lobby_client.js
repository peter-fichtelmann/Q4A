// Main lobby page (lobby.html): creates or joins a room over the /ws/lobby socket and
// then moves on to the room page, or straight into a game against the computer (quick play).
// An invite link (/?join=<room id>) joins its room at once. Classic script; lobby.html calls
// its functions from onclick attributes.

let lobbySocket = null;
// Set while a room for quick play is being created: its game starts without the room page.
let quickPlayRequested = false;

const ROOM_LIST_INTERVAL_MS = 5000;
const RECONNECT_DELAY_MS = 3000;
const QUICK_PLAY_SLOT = 'team_a_chaser_1';

function connectLobby() {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const socket = new WebSocket(`${protocol}//${window.location.host}/ws/lobby`);
    lobbySocket = socket;

    socket.onopen = () => {
        if (currentStatus && currentStatus.message === CONNECTION_ERROR) updateStatus('');
        loadAvailableRooms();
        joinInvitation();
    };

    socket.onmessage = (event) => {
        const message = JSON.parse(event.data);
        handleLobbyMessage(message);
    };

    socket.onclose = () => {
        quickPlayRequested = false;
        updateStatus(CONNECTION_ERROR, 'error');
        setTimeout(connectLobby, RECONNECT_DELAY_MS);
    };
}

const CONNECTION_ERROR = 'No connection to the server. Trying again …';

/** Send a message; false when there is no connection right now. */
function send(message) {
    if (!lobbySocket || lobbySocket.readyState !== WebSocket.OPEN) return false;
    lobbySocket.send(JSON.stringify(message));
    return true;
}

function handleLobbyMessage(message) {
    if (message.player_token) PlayerToken.remember(message.player_id, message.player_token);
    if (message.type === 'room_created') {
        if (quickPlayRequested) {
            const ids = { room_id: message.room_id, player_id: message.player_id };
            send({ type: 'set_room_slot', target_slot: QUICK_PLAY_SLOT, ...ids });
            send({ type: 'start_game', ...ids });
            return;
        }
        redirectToRoomLobby(message.room_id, message.player_id, true);
    } else if (message.type === 'start_successful') {
        window.location.href = `/game?room=${encodeURIComponent(message.room_id)}&player=${encodeURIComponent(message.player_id)}`;
    } else if (message.type === 'start_failed') {
        quickPlayRequested = false;
        updateStatus(message.error, 'error');
    } else if (message.type === 'join_successful') {
        redirectToRoomLobby(message.room_id, message.player_id, false);
    } else if (message.type === 'join_failed') {
        updateStatus('Failed to join room: {error}', 'error', { error: message.error });
    } else if (message.type === 'rooms_list') {
        displayAvailableRooms(message.rooms);
    }
}

/** Open the room page, which attaches to the room with these ids on a socket of its own. */
function redirectToRoomLobby(roomId, playerId, creator) {
    if (!roomId || !playerId) {
        updateStatus('Missing room or player id from server.', 'error');
        return;
    }

    const params = new URLSearchParams({
        room_id: roomId,
        player_id: playerId,
        creator: creator ? '1' : '0'
    });
    window.location.href = `/room?${params.toString()}`;
}

/** Ask for a new room, private unless the switch says otherwise. Name and look come from the last room. */
function createRoom() {
    send({
        type: 'create_room',
        is_public: document.getElementById('publicRoom').checked,
        ...PlayerProfile.identity()
    });
}

/** Play as a chaser right away; the computer has all other positions. The room is private. */
function quickPlay() {
    if (quickPlayRequested) return;
    quickPlayRequested = send({ type: 'create_room', ...PlayerProfile.identity() });
}

function showJoinRoom() {
    document.getElementById('inlineJoinForm').classList.remove('hidden');
    document.getElementById('joinRoomIdInline').focus();
}

/** Ask for the public rooms that are not started or full; the answer goes to displayAvailableRooms. */
function loadAvailableRooms() {
    send({ type: 'list_rooms' });
}

// The rooms of the last list from the server, to redraw them in another language.
let availableRooms = null;

/** Fill the list of public rooms. Left alone when nothing changed, so that a button keeps its focus. */
function displayAvailableRooms(rooms, force = false) {
    if (!force && JSON.stringify(rooms) === JSON.stringify(availableRooms)) return;
    availableRooms = rooms;
    const container = document.getElementById('availableRooms');

    if (rooms.length === 0) {
        const empty = document.createElement('p');
        empty.className = 'hint';
        empty.textContent = I18N.t('No public rooms right now');
        container.replaceChildren(empty);
        return;
    }

    container.replaceChildren(...rooms.map((room) => {
        const row = document.createElement('div');
        row.className = 'room-item';
        const name = document.createElement('strong');
        name.textContent = I18N.t("{name}'s Room", { name: I18N.playerName(room.creator_name) });
        const count = document.createElement('span');
        count.textContent = I18N.t('{count} of {max} players', { count: room.players_count, max: room.max_players });
        const button = document.createElement('button');
        button.className = 'btn btn-small btn-primary';
        button.textContent = I18N.t('Join');
        button.addEventListener('click', () => joinRoom(room.room_id));
        row.append(name, count, button);
        return row;
    }));
}

function joinRoom(roomId) {
    if (!roomId) {
        updateStatus('Please enter room ID', 'error');
        return;
    }
    send({ type: 'join_room', room_id: roomId, ...PlayerProfile.identity() });
}

/** Follow an invite link. The room id leaves the address, so that coming back here does not join again. */
function joinInvitation() {
    const roomId = new URLSearchParams(window.location.search).get('join');
    if (!roomId) return;
    window.history.replaceState(null, '', '/');
    joinRoom(roomId.trim());
}

function hideInlineJoin() {
    document.getElementById('inlineJoinForm').classList.add('hidden');
}

// The status line on screen, { message, type, params }, to redraw it in another language.
let currentStatus = null;

/**
 * Show a status line in the chosen language. `message` is the English text, with {placeholders}
 * for `params`; params.error is a message of the server and gets translated too.
 * `type` ('info' | 'success' | 'error') is added to the line as a CSS class.
 */
function updateStatus(message, type = 'info', params = {}) {
    currentStatus = { message, type, params };
    renderStatus();
}

function renderStatus() {
    const status = document.getElementById('status');
    if (!status || !currentStatus) return;

    const { message, type, params } = currentStatus;
    status.textContent = I18N.t(message, { ...params, error: I18N.t(params.error) });
    status.className = `status ${type}`;
}

document.addEventListener('language-changed', () => {
    renderStatus();
    if (availableRooms) displayAvailableRooms(availableRooms, true);
});

/** The credits are a <dialog>: Escape closes it and the focus goes back to the button. */
function initCredits() {
    const dialog = document.getElementById('credits');
    document.getElementById('creditsButton').addEventListener('click', () => dialog.showModal());
    document.getElementById('creditsClose').addEventListener('click', () => dialog.close());
    // the dialog itself is only hit beside its content
    dialog.addEventListener('click', (event) => { if (event.target === dialog) dialog.close(); });
}

window.addEventListener('load', () => {
    initCredits();
    document.getElementById('inlineJoinForm').addEventListener('submit', (event) => {
        event.preventDefault();
        joinRoom(document.getElementById('joinRoomIdInline').value.trim());
    });
    connectLobby();
    setInterval(() => { if (!document.hidden) loadAvailableRooms(); }, ROOM_LIST_INTERVAL_MS);
});
// Back from a room with the browser's back button: a page out of its cache has no connection anymore.
window.addEventListener('pageshow', (event) => { if (event.persisted) window.location.reload(); });
