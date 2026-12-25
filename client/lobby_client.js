// Main lobby page (lobby.html): creates or joins a room over the /ws/lobby socket and
// then moves on to the room page. Classic script; lobby.html calls its functions from
// onclick attributes.

let lobbySocket = null;
let currentRoom = null;
let currentPlayerId = null;
let isCreator = false;

function connectLobby() {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    lobbySocket = new WebSocket(`${protocol}//${window.location.host}/ws/lobby`);
    
    lobbySocket.onmessage = (event) => {
        const message = JSON.parse(event.data);
        handleLobbyMessage(message);
    };
    
    lobbySocket.onerror = (error) => {
        console.error('Lobby WebSocket error:', error);
        updateStatus('Connection error. Please refresh the page.', 'error');
    };
}

function handleLobbyMessage(message) {
    console.log('Lobby message:', message);
    
    if (message.type === 'room_created') {
        currentRoom = message.room_id;
        currentPlayerId = message.player_id;
        isCreator = true;
        document.getElementById('roomId').textContent = message.room_id;
        document.getElementById('roomStatus').classList.remove('hidden');
        updateStatus('Room created! Room ID: {roomId}', 'info', { roomId: message.room_id });
        redirectToRoomLobby(message.room_id, message.player_id, true);
    } else if (message.type === 'join_successful') {
        currentRoom = message.room_id;
        currentPlayerId = message.player_id;
        updateStatus('Joined room successfully!');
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

/** Ask for a new room. The server ignores player_name and hands out "player N". */
function createRoom() {
    if (!lobbySocket) connectLobby();
    
    lobbySocket.send(JSON.stringify({
        type: 'create_room',
        player_name: 'Player'
    }));
}

function showJoinRoom() {
    // Show inline quick-join form below the buttons.
    if (!lobbySocket) connectLobby();

    const inline = document.getElementById('inlineJoinForm');
    if (inline) {
        inline.classList.remove('hidden');
        loadAvailableRooms();
        const rid = document.getElementById('joinRoomIdInline');
        if (rid) rid.focus();
        return;
    }

    // Fallback to modal if inline form not present
    const modal = document.getElementById('joinRoomModal');
    if (modal) {
        modal.classList.remove('hidden');
        loadAvailableRooms();
    }
}

function closeJoinRoom() {
    document.getElementById('joinRoomModal').classList.add('hidden');
}

/** Ask for the rooms that are not started or full; the answer goes to displayAvailableRooms. */
function loadAvailableRooms() {
    if (!lobbySocket) connectLobby();
    
    lobbySocket.send(JSON.stringify({
        type: 'list_rooms'
    }));
}

// The rooms of the last list from the server, to redraw them in another language.
let availableRooms = null;

/** Fill the room list, which is part of the join modal (the inline join form has none). */
function displayAvailableRooms(rooms) {
    availableRooms = rooms;
    const container = document.getElementById('availableRooms');
    if (!container) return;

    container.innerHTML = '';
    
    if (rooms.length === 0) {
        container.innerHTML = `<p>${I18N.t('No available rooms')}</p>`;
        return;
    }
    
    rooms.forEach(room => {
        const div = document.createElement('div');
        div.className = 'room-item';
        div.innerHTML = `
            <p><strong></strong> (${room.players_count}/${room.max_players})</p>
            <button onclick="selectRoom('${room.room_id}')" class="btn btn-small">${I18N.t('Select')}</button>
        `;
        div.querySelector('strong').textContent = I18N.t("{name}'s Room", { name: I18N.playerName(room.creator_name) });
        container.appendChild(div);
    });
}

/** Copy a listed room's id into the join inputs; joining still takes the Join button. */
function selectRoom(roomId) {
    const inlineId = document.getElementById('joinRoomIdInline');
    const modalId = document.getElementById('joinRoomId');
    if (inlineId) inlineId.value = roomId;
    if (modalId) modalId.value = roomId;
}

function joinRoom() {
    // Prefer inline input (shown after clicking Join). Fall back to modal input.
    const roomIdEl = document.getElementById('joinRoomIdInline') || document.getElementById('joinRoomId');

    const roomId = roomIdEl ? roomIdEl.value.trim() : '';

    console.log('Attempting to join room', { roomId });

    if (!roomId) {
        updateStatus('Please enter room ID', 'error');
        return;
    }
    
    if (!lobbySocket) connectLobby();
    
    lobbySocket.send(JSON.stringify({
        type: 'join_room',
        room_id: roomId,
        player_name: 'Player'
    }));
    
    // Hide inline form if present, otherwise close modal.
    const inline = document.getElementById('inlineJoinForm');
    if (inline) inline.classList.add('hidden');
    else closeJoinRoom();
}

function copyRoomId() {
    const roomIdEl = document.getElementById('roomId');
    if (!roomIdEl) {
        updateStatus('No Room ID to copy', 'error');
        return;
    }
    const roomId = roomIdEl.textContent || roomIdEl.innerText || '';
    if (!roomId) {
        updateStatus('No Room ID to copy', 'error');
        return;
    }

    navigator.clipboard.writeText(roomId).then(() => {
        updateStatus('Room ID copied to clipboard!', 'success');
    }).catch((err) => {
        console.error('Copy failed', err);
        updateStatus('Failed to copy Room ID', 'error');
    });
}

function hideInlineJoin() {
    const inline = document.getElementById('inlineJoinForm');
    if (inline) inline.classList.add('hidden');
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
    if (availableRooms) displayAvailableRooms(availableRooms);
});

// Connect to lobby on page load
window.addEventListener('load', () => {
    connectLobby();
});
