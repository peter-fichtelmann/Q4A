// Room lobby page (room.html): names, positions by drag and drop, computer skill and the
// start button, all sent over the /ws/lobby socket. The server's answers redraw the page.
// The game's settings menu embeds the same page (?ingame=1) to change these mid-game.

let lobbySocket = null;
let currentRoom = null;
let currentPlayerId = null;
let isCreator = false;
// Human players in the room: { id, name, team, role }; computer players are not listed.
let roomPlayers = [];
// Slot id ('team_a_chaser_1') -> id of the player in it, or null.
let roomSlots = {};
let teamNames = ['Team A', 'Team B'];
// Skill level of the computer controlled players of team 0 and team 1.
let cpuSkill = ['medium', 'medium'];
const CPU_SKILL_ELEMENT_IDS = ['teamASkill', 'teamBSkill'];
// Startup role -> slot id that has it, for team 0 and team 1 (who starts where, see core/game_startup.py).
let startupRoles = [{}, {}];
// Seconds the players have to choose a position or be ready before the game, null for no limit.
let startupTimeLimit = 20;
const DEFAULT_STARTUP_TIME_LIMIT = 20;
// Whether the main lobby lists the room.
let isPublic = false;
// Game minutes until the seekers enter, and what the creator can choose (as in config.py).
let seekerMinutes = 20;
const SEEKER_MINUTES_CHOICES = [20, 10, 5];
let gameStarted = false;
// A wait before reconnecting after the connection was lost.
const RECONNECT_DELAY_MS = 2000;
// Startup roles that a position can have (same as STARTUP_ROLE_POSITIONS on the server).
const STARTUP_ROLES_OF_POSITION = {
    chaser: ['volleyball_runner', 'offensive'],
    keeper: ['volleyball_runner', 'offensive'],
    beater: ['dodgeball_runner'],
};
const STARTUP_ROLE_LABELS = {
    volleyball_runner: 'Volleyball runner',
    dodgeball_runner: 'Dodgeball runner',
    offensive: "Starts in opponents' half",
};
const STARTUP_ROLE_TITLES = {
    volleyball_runner: 'Runs for the volleyball at the start of the game. One player per team: switch it on for someone else to change it.',
    dodgeball_runner: 'Runs for the dodgeball on the midline at the start of the game. One player per team: switch it on for someone else to change it.',
    offensive: "Starts the game in the half of the opponents. One player per team: switch it on for someone else to change it.",
};

// Slot id -> edited look of its computer player; people have theirs as `appearance` in roomPlayers.
let slotAppearances = {};

function getRequiredParams() {
    const params = new URLSearchParams(window.location.search);
    const roomId = params.get('room_id');
    const playerId = params.get('player_id');
    const creatorFlag = params.get('creator') === '1';
    return { roomId, playerId, creatorFlag };
}

/** Open the lobby socket and attach it to this page's room and player. */
function connectLobby() {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    lobbySocket = new WebSocket(`${protocol}//${window.location.host}/ws/lobby`);

    lobbySocket.onopen = () => {
        lobbySocket.send(JSON.stringify({
            type: 'attach_room_lobby',
            room_id: currentRoom,
            player_id: currentPlayerId,
            player_token: PlayerToken.get(currentPlayerId)
        }));
    };

    lobbySocket.onmessage = (event) => {
        const message = JSON.parse(event.data);
        handleLobbyMessage(message);
    };

    lobbySocket.onclose = () => {
        updateStatus('No connection to the server. Trying again …', 'error');
        setTimeout(connectLobby, RECONNECT_DELAY_MS);
    };
}

function handleLobbyMessage(message) {
    if (message.type === 'attach_successful') {
        currentRoom = message.room_id;
        currentPlayerId = message.player_id;
        renderRoomHeader();
        applyRoomState(message);
        updateStatus('Connected to room lobby.', 'info');
    } else if (message.type === 'players_updated') {
        applyRoomState(message);
    } else if (message.type === 'attach_failed') {
        updateStatus('Unable to attach to room: {error}', 'error', { error: message.error });
    } else if (message.type === 'update_failed') {
        if (message.reason === 'language_policy') {
            showPolicyBanner(message.error);
        } else {
            updateStatus(message.error || 'Failed to update room assignment.', 'error');
        }
        // A rejected name: put the accepted one back into the input.
        if (message.field === 'name') renderBoard();
        if (message.field === 'team_name') renderTeamNames(true);
        if (message.field === 'cpu_skill') renderCpuSkill();
        if (message.field === 'set_startup_role') renderBoard();
        if (message.field === 'set_room_settings') renderRoomSettings(true);
    } else if (message.type === 'start_failed') {
        updateStatus(message.error || 'Failed to start game.', 'error');
    } else if (message.type === 'start_successful') {
        const roomId = message.room_id || currentRoom;
        const playerId = message.player_id || currentPlayerId;
        if (roomId && playerId) {
            openGamePage(roomId, playerId);
        } else {
            updateStatus('Game started, but no player id was provided.', 'error');
        }
    }
}

function renderRoomHeader() {
    const roomIdEl = document.getElementById('roomId');
    if (roomIdEl) roomIdEl.textContent = currentRoom || '';
}

/** Store and draw the room state in a server message; the tutorial listens to 'q4a:room_state'. */
function applyRoomState(message) {
    const { team_names: names, cpu_skill: skill, startup_roles: roles, startup_time_limit: timeLimit } = message;
    slotAppearances = message.slot_appearances || {};
    // it can change: when the creator leaves, somebody else takes over
    isCreator = message.creator_player_id === currentPlayerId;
    isPublic = Boolean(message.is_public);
    if (message.seeker_minutes !== undefined) seekerMinutes = message.seeker_minutes;
    gameStarted = Boolean(message.game_started);
    const players = message.players || [];
    const slots = message.slots || {};
    roomPlayers = players;
    roomSlots = slots;
    if (Array.isArray(names) && names.length === 2) teamNames = names;
    if (Array.isArray(skill) && skill.length === 2) cpuSkill = skill;
    if (Array.isArray(roles) && roles.length === 2) startupRoles = roles;
    if (timeLimit !== undefined) startupTimeLimit = timeLimit;
    const me = roomPlayers.find((p) => p.id === currentPlayerId);
    if (me) PlayerProfile.remember(me);
    toggleStartButton();
    renderRoomVisibility();
    renderRoomSettings(false);
    renderTeamNames(false);
    renderCpuSkill();
    renderBoard();
    document.dispatchEvent(new CustomEvent('q4a:room_state', {
        detail: { players, slots, playerId: currentPlayerId, cpuSkill }
    }));
}

// Marks the active level in both teams' "Computer skill" controls.
function renderCpuSkill() {
    CPU_SKILL_ELEMENT_IDS.forEach((elementId, team) => {
        const container = document.getElementById(elementId);
        if (!container) return;
        container.querySelectorAll('.cpu-skill-btn').forEach((button) => {
            const active = button.dataset.level === cpuSkill[team];
            button.classList.toggle('active', active);
            button.setAttribute('aria-pressed', active ? 'true' : 'false');
        });
    });
}

// Everyone in the room may set the computer skill of either team, so no creator check.
// The buttons only send; the highlight follows the server's players_updated.
function initCpuSkillControls() {
    CPU_SKILL_ELEMENT_IDS.forEach((elementId, team) => {
        const container = document.getElementById(elementId);
        if (!container) return;
        container.querySelectorAll('.cpu-skill-btn').forEach((button) => {
            button.addEventListener('click', () => {
                const level = button.dataset.level;
                if (level !== cpuSkill[team]) updateCpuSkill(team, level);
            });
        });
    });
    renderCpuSkill();
}

// The creator may rename both teams, a player only their own (same rule as the server's).
function canRenameTeam(team) {
    if (isCreator) return true;
    const me = roomPlayers.find((p) => p.id === currentPlayerId);
    return Boolean(me) && Number(me.team) === team && me.role !== 'spectator';
}

// The team headings: an input for the teams this player may rename, plain text otherwise.
// An input that has focus is left alone unless `force`, so other players' updates do not
// wipe what is being typed.
function renderTeamNames(force) {
    ['teamAName', 'teamBName'].forEach((elementId, team) => {
        const heading = document.getElementById(elementId);
        if (!heading) return;
        const existing = heading.querySelector('.team-name-input');
        if (!force && existing && document.activeElement === existing) return;

        heading.innerHTML = '';
        if (!canRenameTeam(team)) {
            heading.textContent = teamNames[team];
            return;
        }
        const input = document.createElement('input');
        input.type = 'text';
        input.className = 'team-name-input';
        input.maxLength = 24;
        input.value = teamNames[team];
        input.title = I18N.t('Rename team');

        const submit = () => {
            const newName = (input.value || '').trim();
            if (!newName) {
                input.value = teamNames[team];
                return;
            }
            if (newName === teamNames[team]) return;
            updateTeamName(team, newName);
        };
        input.addEventListener('keydown', (event) => {
            if (event.key === 'Enter') {
                event.preventDefault();
                input.blur();
            }
        });
        input.addEventListener('blur', submit);
        heading.appendChild(input);
    });
}

/** Rebuild both teams' slots and the spectator box, which holds everybody without a slot. */
function renderBoard() {
    const teamAEl = document.getElementById('teamASlots');
    const teamBEl = document.getElementById('teamBSlots');
    const spectatorEl = document.getElementById('spectatorDropzone');
    if (!teamAEl || !teamBEl || !spectatorEl) return;

    teamAEl.innerHTML = '';
    teamBEl.innerHTML = '';
    spectatorEl.innerHTML = '';

    const playersById = {};
    roomPlayers.forEach((p) => {
        playersById[p.id] = p;
    });

    Object.keys(roomSlots)
        .filter((slotId) => slotId.startsWith('team_a_'))
        .sort()
        .forEach((slotId) => teamAEl.appendChild(buildSlotElement(slotId, playersById)));

    Object.keys(roomSlots)
        .filter((slotId) => slotId.startsWith('team_b_'))
        .sort()
        .forEach((slotId) => teamBEl.appendChild(buildSlotElement(slotId, playersById)));

    const slottedPlayerIds = new Set(Object.values(roomSlots).filter((pid) => pid));
    roomPlayers
        .filter((p) => !slottedPlayerIds.has(p.id))
        .forEach((p) => spectatorEl.appendChild(buildPlayerCard(p)));
}

function buildSlotElement(slotId, playersById) {
    const wrapper = document.createElement('div');
    wrapper.className = 'slot-box role-slot';
    wrapper.dataset.slotId = slotId;

    const role = getRoleForSlot(slotId);
    const roleColor = getRoleColor(role);
    if (roleColor) {
        wrapper.style.setProperty('--slot-role-color', roleColor);
    }

    const label = document.createElement('div');
    label.className = 'slot-label';
    label.textContent = formatSlotLabel(slotId);
    wrapper.appendChild(label);
    wrapper.appendChild(buildAppearanceButton(slotId));

    const assignedPlayerId = roomSlots[slotId];
    if (assignedPlayerId && playersById[assignedPlayerId]) {
        wrapper.appendChild(buildPlayerCard(playersById[assignedPlayerId]));
    } else {
        const empty = document.createElement('div');
        empty.className = 'slot-empty';
        empty.textContent = I18N.t('Drop here');
        wrapper.appendChild(empty);
    }

    const switches = buildStartupSwitches(slotId);
    if (switches) wrapper.appendChild(switches);
    return wrapper;
}

// --- Appearance popup (pen of a slot, appearance_editor.js) ---

/**
 * The pen of a slot. Everyone may edit their own look, which stays with them when they change
 * position, and those of the computer players on the free positions.
 */
function buildAppearanceButton(slotId) {
    const occupant = roomSlots[slotId];
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'appearance-btn';
    button.textContent = '\u270E\uFE0E'; // pen, as text and not as an emoji
    button.disabled = Boolean(occupant) && occupant !== currentPlayerId;
    button.title = appearanceTitle(slotId);
    button.setAttribute('aria-label', `${button.title} (${formatSlotLabel(slotId)})`);
    button.addEventListener('click', () => openAppearancePopup(slotId));
    return button;
}

function appearanceTitle(slotId) {
    const occupant = roomSlots[slotId];
    if (!occupant) return I18N.t("Edit the computer player's appearance");
    if (occupant === currentPlayerId) return I18N.t('Edit your appearance');
    return I18N.t('Only the players themselves can change their appearance');
}

async function openAppearancePopup(slotId) {
    try {
        const editor = await import('/client/appearance_editor.js');
        const own = roomSlots[slotId] === currentPlayerId;
        const me = roomPlayers.find((p) => p.id === currentPlayerId);
        const teams = (window.CLIENT_COLORS || {}).teams || {};
        editor.openAppearanceEditor({
            player: {
                roomId: currentRoom,
                // the same key as GameRoom.build_looks(), so that the game shows the same head
                key: own ? currentPlayerId : slotId,
                appearance: (own ? me && me.appearance : slotAppearances[slotId]) || null,
            },
            colours: {
                band: getRoleColor(getRoleForSlot(slotId)),
                jersey: slotId.startsWith('team_a_') ? teams.a : teams.b,
            },
            title: appearanceTitle(slotId),
            onSave: (appearance) => updateAppearance(slotId, appearance),
        });
    } catch (error) {
        console.error('Appearance popup failed', error);
        updateStatus('The appearance cannot be edited: this browser does not show 3D graphics.', 'error');
    }
}

/**
 * The switches of a slot for its startup roles, null for seekers. Everyone may use them, like the
 * computer skill. Exactly one slot per team has each role, so one that is on cannot be switched
 * off, only on for another slot.
 */
function buildStartupSwitches(slotId) {
    const roles = STARTUP_ROLES_OF_POSITION[getRoleForSlot(slotId)];
    if (!roles) return null;
    const team = slotId.startsWith('team_a_') ? 0 : 1;
    const container = document.createElement('div');
    container.className = 'startup-switches';
    roles.forEach((role) => {
        const active = startupRoles[team][role] === slotId;
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'startup-switch';
        button.dataset.startupRole = role;
        button.setAttribute('role', 'switch');
        button.setAttribute('aria-checked', active ? 'true' : 'false');
        button.title = I18N.t(STARTUP_ROLE_TITLES[role]);
        const track = document.createElement('span');
        track.className = 'startup-switch-track';
        const label = document.createElement('span');
        label.textContent = I18N.t(STARTUP_ROLE_LABELS[role]);
        button.append(track, label);
        button.addEventListener('click', () => { if (!active) updateStartupRole(slotId, role); });
        container.appendChild(button);
    });
    return container;
}

// --- Settings popup (button in the bar on the left) ---

function renderRoomVisibility() {
    document.getElementById('roomVisibility').textContent = I18N.t(isPublic
        ? 'Public room: anyone can join from the main lobby.'
        : 'Private room: others need the invite link or the Room ID.');
}

/** Show the room's settings. The input of the time limit is left alone while it has focus, unless `force`. */
function renderRoomSettings(force) {
    const publicBox = document.getElementById('roomIsPublic');
    publicBox.checked = isPublic;
    const minutes = document.getElementById('seekerMinutes');
    minutes.replaceChildren(...SEEKER_MINUTES_CHOICES.map((value) => new Option(I18N.t('{minutes} minutes', { minutes: value }), String(value))));
    minutes.value = String(seekerMinutes);
    // the server refuses changes once the game runs
    publicBox.disabled = minutes.disabled = !isCreator || gameStarted;
    const limitOn = document.getElementById('startupLimitOn');
    const seconds = document.getElementById('startupLimitSeconds');
    const enabled = startupTimeLimit !== null;
    limitOn.checked = enabled;
    if (enabled && (force || document.activeElement !== seconds)) seconds.value = startupTimeLimit;
    if (!seconds.value) seconds.value = DEFAULT_STARTUP_TIME_LIMIT;
    limitOn.disabled = !isCreator || gameStarted;
    seconds.disabled = !isCreator || gameStarted || !enabled;
    document.getElementById('roomSettingsHint').classList.toggle('hidden', isCreator);
}

function toggleRoomSettings(open) {
    document.getElementById('roomSettings').classList.toggle('hidden', !open);
    document.getElementById(open ? 'roomSettingsClose' : 'roomSettingsButton').focus();
}

function initRoomSettings() {
    const backdrop = document.getElementById('roomSettings');
    const limitOn = document.getElementById('startupLimitOn');
    const seconds = document.getElementById('startupLimitSeconds');
    document.getElementById('roomSettingsButton').addEventListener('click', () => toggleRoomSettings(true));
    document.getElementById('roomSettingsClose').addEventListener('click', () => toggleRoomSettings(false));
    backdrop.addEventListener('click', (event) => { if (event.target === backdrop) toggleRoomSettings(false); });
    document.addEventListener('keydown', (event) => {
        if (event.key === 'Escape' && !backdrop.classList.contains('hidden')) toggleRoomSettings(false);
    });

    const submit = () => {
        // the allowed range is the one of the input in room.html, the server checks it again
        const value = Math.round(Number(seconds.value)) || DEFAULT_STARTUP_TIME_LIMIT;
        seconds.value = Math.min(Number(seconds.max), Math.max(Number(seconds.min), value));
        // null: no limit
        updateRoomSettings({ startup_time_limit: limitOn.checked ? Number(seconds.value) : null });
    };
    const publicBox = document.getElementById('roomIsPublic');
    publicBox.addEventListener('change', () => updateRoomSettings({ is_public: publicBox.checked }));
    const minutes = document.getElementById('seekerMinutes');
    minutes.addEventListener('change', () => updateRoomSettings({ seeker_minutes: Number(minutes.value) }));
    limitOn.addEventListener('change', submit);
    seconds.addEventListener('change', submit);
    renderRoomSettings(true);
}

/** A player's box. Only this client's own one can be dragged and has an input for the name. */
function buildPlayerCard(player) {
    const card = document.createElement('div');
    card.className = 'player-card';
    if (player.id === currentPlayerId) card.classList.add('me');

    const draggable = player.id === currentPlayerId;

    if (draggable) {
        const nameInput = document.createElement('input');
        nameInput.type = 'text';
        nameInput.className = 'player-name-input';
        nameInput.maxLength = 32;
        const shownName = I18N.playerName(player.name) || '';
        nameInput.value = shownName;
        nameInput.placeholder = I18N.t('Enter name');

        const submitName = () => {
            const newName = (nameInput.value || '').trim();
            if (!newName) {
                nameInput.value = shownName;
                return;
            }
            if (newName === shownName) return;
            updatePlayerName(newName);
        };

        nameInput.addEventListener('click', (event) => event.stopPropagation());
        nameInput.addEventListener('mousedown', (event) => event.stopPropagation());
        nameInput.addEventListener('keydown', (event) => {
            event.stopPropagation();
            if (event.key === 'Enter') {
                event.preventDefault();
                submitName();
                nameInput.blur();
            }
        });
        nameInput.addEventListener('blur', submitName);
        card.appendChild(nameInput);
    } else {
        card.textContent = I18N.playerName(player.name);
    }

    if (draggable) {
        card.addEventListener('pointerdown', (event) => beginCardDrag(event, card));
    }

    return card;
}

// --- Pointer-based drag and drop (works with both mouse and touch) ---

// Pointer travel before a press on the card counts as a drag.
const DRAG_THRESHOLD_PX = 6;
// The drag in progress (pointer, card, ghost copy, hovered drop target), or null.
let dragState = null;

// --- Auto-scroll while dragging near the top/bottom edge of the screen ---

const EDGE_SCROLL_ZONE_PX = 60;
const EDGE_SCROLL_MAX_SPEED = 16; // px per animation frame, reached at the very edge
let autoScrollSpeed = 0;
let autoScrollRAF = null;

function updateAutoScroll(clientY) {
    const viewportHeight = window.innerHeight;
    let speed = 0;
    if (clientY < EDGE_SCROLL_ZONE_PX) {
        speed = -EDGE_SCROLL_MAX_SPEED * (1 - clientY / EDGE_SCROLL_ZONE_PX);
    } else if (clientY > viewportHeight - EDGE_SCROLL_ZONE_PX) {
        speed = EDGE_SCROLL_MAX_SPEED * (1 - (viewportHeight - clientY) / EDGE_SCROLL_ZONE_PX);
    }
    autoScrollSpeed = speed;

    if (speed !== 0 && !autoScrollRAF) {
        autoScrollRAF = requestAnimationFrame(runAutoScroll);
    } else if (speed === 0 && autoScrollRAF) {
        cancelAnimationFrame(autoScrollRAF);
        autoScrollRAF = null;
    }
}

function runAutoScroll() {
    if (!dragState || autoScrollSpeed === 0) {
        autoScrollRAF = null;
        return;
    }
    window.scrollBy(0, autoScrollSpeed);
    if (dragState.lastClientX !== undefined) {
        updateDropTarget(findDropTargetAt(dragState.lastClientX, dragState.lastClientY));
    }
    autoScrollRAF = requestAnimationFrame(runAutoScroll);
}

function stopAutoScroll() {
    if (autoScrollRAF) {
        cancelAnimationFrame(autoScrollRAF);
        autoScrollRAF = null;
    }
    autoScrollSpeed = 0;
}

function beginCardDrag(event, card) {
    if (event.pointerType === 'mouse' && event.button !== 0) return;
    if (event.target.closest('.player-name-input')) return;
    if (dragState) return;
    event.preventDefault();

    const rect = card.getBoundingClientRect();
    dragState = {
        pointerId: event.pointerId,
        startX: event.clientX,
        startY: event.clientY,
        offsetX: event.clientX - rect.left,
        offsetY: event.clientY - rect.top,
        width: rect.width,
        card,
        ghost: null,
        active: false,
        dropTarget: null
    };
    window.addEventListener('pointermove', onCardDragMove);
    window.addEventListener('pointerup', onCardDragEnd);
    window.addEventListener('pointercancel', onCardDragCancel);
}

function onCardDragMove(event) {
    if (!dragState || event.pointerId !== dragState.pointerId) return;
    if (!dragState.active) {
        const dist = Math.hypot(event.clientX - dragState.startX, event.clientY - dragState.startY);
        if (dist < DRAG_THRESHOLD_PX) return;
        activateCardDrag();
    }
    dragState.lastClientX = event.clientX;
    dragState.lastClientY = event.clientY;
    positionDragGhost(event.clientX, event.clientY);
    updateDropTarget(findDropTargetAt(event.clientX, event.clientY));
    updateAutoScroll(event.clientY);
}

/** Start the visible part of the drag: a copy of the card that follows the pointer. */
function activateCardDrag() {
    const ghost = dragState.card.cloneNode(true);
    ghost.classList.add('drag-ghost');
    ghost.classList.remove('dragging');
    ghost.style.width = `${dragState.width}px`;
    document.body.appendChild(ghost);
    dragState.ghost = ghost;
    dragState.active = true;
    dragState.card.classList.add('dragging');
}

function positionDragGhost(clientX, clientY) {
    if (!dragState.ghost) return;
    dragState.ghost.style.left = `${clientX - dragState.offsetX}px`;
    dragState.ghost.style.top = `${clientY - dragState.offsetY}px`;
}

/** The slot box or spectator box under a viewport position, or null. */
function findDropTargetAt(clientX, clientY) {
    const el = document.elementFromPoint(clientX, clientY);
    if (!el) return null;
    return el.closest('.slot-box[data-slot-id]') || el.closest('#spectatorDropzone');
}

function updateDropTarget(target) {
    if (dragState.dropTarget === target) return;
    if (dragState.dropTarget) dragState.dropTarget.classList.remove('slot-hover');
    dragState.dropTarget = target;
    if (target) target.classList.add('slot-hover');
}

function onCardDragEnd(event) {
    if (!dragState || event.pointerId !== dragState.pointerId) return;
    const wasActive = dragState.active;
    const target = wasActive ? findDropTargetAt(event.clientX, event.clientY) : null;
    cleanupCardDrag();
    if (!target) return;

    if (target.id === 'spectatorDropzone') {
        setPlayerSlot(null);
        return;
    }
    const slotId = target.dataset.slotId;
    if (roomSlots[slotId] === currentPlayerId) return;
    if (roomSlots[slotId]) {
        updateStatus('That slot is already occupied.', 'error');
        return;
    }
    setPlayerSlot(slotId);
}

function onCardDragCancel(event) {
    if (!dragState || event.pointerId !== dragState.pointerId) return;
    cleanupCardDrag();
}

function cleanupCardDrag() {
    window.removeEventListener('pointermove', onCardDragMove);
    window.removeEventListener('pointerup', onCardDragEnd);
    window.removeEventListener('pointercancel', onCardDragCancel);
    stopAutoScroll();
    if (dragState.ghost) dragState.ghost.remove();
    if (dragState.dropTarget) dragState.dropTarget.classList.remove('slot-hover');
    dragState.card.classList.remove('dragging');
    dragState = null;
}

function updatePlayerName(name) {
    if (!currentRoom || !currentPlayerId || !lobbySocket) return;

    lobbySocket.send(JSON.stringify({
        type: 'update_player',
        room_id: currentRoom,
        player_id: currentPlayerId,
        name
    }));
}

function updateTeamName(team, name) {
    if (!currentRoom || !currentPlayerId || !lobbySocket) return;

    lobbySocket.send(JSON.stringify({
        type: 'update_team_name',
        room_id: currentRoom,
        player_id: currentPlayerId,
        team,
        name
    }));
}

function updateCpuSkill(team, level) {
    if (!currentRoom || !currentPlayerId || !lobbySocket) return;

    lobbySocket.send(JSON.stringify({
        type: 'set_cpu_skill',
        room_id: currentRoom,
        player_id: currentPlayerId,
        team,
        level
    }));
}

function updateStartupRole(slotId, role) {
    if (!currentRoom || !currentPlayerId || !lobbySocket) return;

    lobbySocket.send(JSON.stringify({
        type: 'set_startup_role',
        room_id: currentRoom,
        player_id: currentPlayerId,
        slot: slotId,
        startup_role: role
    }));
}

/** Set the look of the player in a slot, null for the random one. */
function updateAppearance(slotId, appearance) {
    if (!currentRoom || !currentPlayerId || !lobbySocket) return;

    lobbySocket.send(JSON.stringify({
        type: 'set_appearance',
        room_id: currentRoom,
        player_id: currentPlayerId,
        slot: slotId,
        appearance
    }));
}

/** Change room settings (creator only): startup_time_limit, is_public, seeker_minutes. */
function updateRoomSettings(settings) {
    if (!currentRoom || !currentPlayerId || !lobbySocket) return;

    lobbySocket.send(JSON.stringify({
        type: 'set_room_settings',
        room_id: currentRoom,
        player_id: currentPlayerId,
        ...settings
    }));
}

/** 'team_a_chaser_1' -> 'Chaser 1' */
function formatSlotLabel(slotId) {
    const parts = slotId.split('_');
    if (parts.length !== 4) return slotId;
    const role = parts[2];
    const idx = parts[3];
    return `${role.charAt(0).toUpperCase()}${role.slice(1)} ${idx}`;
}

function getRoleForSlot(slotId) {
    const parts = slotId.split('_');
    if (parts.length !== 4) return '';
    return parts[2];
}

function getRoleColor(role) {
    const palette = window.CLIENT_COLORS || {};
    const roles = palette.roles || {};
    const fallback = {
        keeper: '#7cfc00',
        chaser: '#ffffff',
        beater: '#000000',
        seeker: '#ffff00'
    };
    return roles[role] || fallback[role] || '#b6bfd3';
}

/** Ask to move this player to a slot; null makes them a spectator. Also called by the tutorial. */
function setPlayerSlot(targetSlot) {
    if (!currentRoom || !currentPlayerId || !lobbySocket) return;

    lobbySocket.send(JSON.stringify({
        type: 'set_room_slot',
        room_id: currentRoom,
        player_id: currentPlayerId,
        target_slot: targetSlot
    }));
}

/**
 * Only the creator gets the start button, and nobody while the page is embedded in the game. Once
 * the game runs, it takes everybody there who comes later.
 */
function toggleStartButton() {
    const startBtn = document.getElementById('startBtn');
    if (!startBtn) return;
    if (document.body.classList.contains('ingame')) {
        startBtn.classList.add('hidden');
        return;
    }

    startBtn.classList.toggle('hidden', !isCreator && !gameStarted);
    I18N.mark(startBtn, { text: gameStarted ? 'Enter the running game' : 'Start Game' });
}

function openGamePage(roomId, playerId) {
    window.location.href = `/game?room=${encodeURIComponent(roomId)}&player=${encodeURIComponent(playerId)}`;
}

function startGame() {
    if (gameStarted && currentRoom && currentPlayerId) {
        openGamePage(currentRoom, currentPlayerId);
        return;
    }
    if (!isCreator) {
        updateStatus('Only the room creator can start the game.', 'error');
        return;
    }

    if (!currentRoom || !currentPlayerId || !lobbySocket) return;

    lobbySocket.send(JSON.stringify({
        type: 'start_game',
        room_id: currentRoom,
        player_id: currentPlayerId
    }));
}

function copyRoomId() {
    if (!currentRoom) return;
    navigator.clipboard.writeText(currentRoom).then(() => {
        updateStatus('Room ID copied to clipboard!', 'success');
    }).catch((err) => {
        console.error('Copy failed', err);
        updateStatus('Failed to copy Room ID.', 'error');
    });
}

/** Copy a link that brings others straight into this room (joinInvitation in lobby_client.js). */
function copyInviteLink() {
    if (!currentRoom) return;
    navigator.clipboard.writeText(`${window.location.origin}/?join=${encodeURIComponent(currentRoom)}`).then(() => {
        updateStatus('Invite link copied to clipboard!', 'success');
    }).catch((err) => {
        console.error('Copy failed', err);
        updateStatus('Failed to copy the invite link.', 'error');
    });
}

function goBackToLobby() {
    window.location.href = '/';
}

const POLICY_BANNER_MS = 10000;
let policyBannerTimer = null;

// Red banner across the top of the page for a name rejected by the language policy.
function showPolicyBanner(message) {
    const banner = document.getElementById('policyBanner');
    if (!banner) return;
    I18N.mark(document.getElementById('policyBannerText'), {
        text: message || 'That name goes against our language policy. Please choose another one.',
    });
    banner.classList.remove('hidden');
    clearTimeout(policyBannerTimer);
    policyBannerTimer = setTimeout(hidePolicyBanner, POLICY_BANNER_MS);
}

function hidePolicyBanner() {
    clearTimeout(policyBannerTimer);
    const banner = document.getElementById('policyBanner');
    if (banner) banner.classList.add('hidden');
}

// The status line on screen, { message, type, params }, to redraw it in another language.
let currentStatus = null;

/**
 * Show a status line in the chosen language. `message` is the English text, with {placeholders}
 * for `params`; params.error is a message of the server and gets translated too.
 * `type` ('info' | 'success' | 'error') is added to the line as a CSS class.
 */
const CONFIRMATION_TIME = 4000; // ms

function updateStatus(message, type = 'info', params = {}) {
    const newStatus = { message, type, params };
    currentStatus = newStatus;
    renderStatus();
    if (type !== 'success') return;
    setTimeout(() => {
        if (currentStatus !== newStatus) return;
        currentStatus = null;
        document.getElementById('status').className = 'status';
    }, CONFIRMATION_TIME);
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
    renderTeamNames(true);
    renderBoard();
    renderRoomSettings(true);
    renderRoomVisibility();
});

window.addEventListener('load', () => {
    const params = getRequiredParams();
    initCpuSkillControls();
    initRoomSettings();

    if (!params.roomId || !params.playerId) {
        updateStatus('Missing room_id or player_id in URL.', 'error');
        return;
    }

    // Embedded in the game's settings menu: positions only, no start or navigation.
    if (new URLSearchParams(window.location.search).get('ingame') === '1') {
        document.body.classList.add('ingame');
    }

    currentRoom = params.roomId;
    currentPlayerId = params.playerId;
    isCreator = params.creatorFlag;
    renderRoomHeader();
    toggleStartButton();
    connectLobby();
});
