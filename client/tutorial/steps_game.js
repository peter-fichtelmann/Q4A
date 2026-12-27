// Game-page tutorial: controls + startup + rules.
// Talks to the server's TutorialDirector via {type:'tutorial_step'} messages
// and listens for tutorial_event messages (success / progress / role_change / ball_added / ball_removed).

import {
    runSections, loadState, clearState, saveState, currentPart, returnToTutorialRoom, askWhatNext, FREE_PLAY,
} from './engine.js';
import { COMPLETE } from './parts.js';
import { clearAll } from './bubble_engine.js';
import { QUIPS } from './donatella.js';
import * as A from './anchors.js';

// ---- context ----

const eventListeners = new Set();

// Scenarios that allow claiming the third dodgeball (mirrors CLAIM_SCENARIOS in
// tutorial_director.py); everywhere else the claim button stays hidden.
const CLAIM_SCENARIOS = new Set(['claim_practice', 'claim_rules_demo', 'free_play']);

const context = {
    isTouch: false,
    moveAccum: 0,
    lastPos: null,
    getObstacles: () => A.obstacleRects(),
    // The trainee's own player must never end up under a speech bubble.
    getCriticalRects: () => {
        const rect = A.playerRect(A.traineeId(), 2.0);
        return rect ? [rect] : [];
    },
    // The 3D cameras move with the play; the bird's eye view stands still.
    isCameraMoving: () => cameraMode() !== 'topdown',
    // The view through the player's eyes ends with the camera tour, however the trainee left it.
    onStepEnter(step) {
        const state = A.state();
        if (!state) return;
        state.view.allInTutorial = Boolean(step.allCameras);
        if (!step.allCameras && A.view().wantedView() === 'player') {
            const start = context.cameraTour ? context.cameraTour.start : 'topdown';
            A.view().setView(start === 'player' ? 'topdown' : start);
        }
    },
    setCameraTarget(getPosition) {
        const state = A.state();
        if (state) state.view.focus = getPosition;
    },
    sendScenario(name) {
        const state = A.state();
        context.scenario = name;
        if (state) state.claimDisabled = !CLAIM_SCENARIOS.has(name);
        if (state && state.gameSocket && state.gameSocket.readyState === WebSocket.OPEN) {
            state.gameSocket.send(JSON.stringify({ type: 'tutorial_step', step: name }));
        }
    },
    onTutorialEvent(handler) {
        eventListeners.add(handler);
        return () => eventListeners.delete(handler);
    },
    // ‹ / ‹‹ from the first section of this page walk back onto the room page.
    // The tutorial room keeps running; pressing Start there returns here (the
    // server treats an already-started room's Start as an idempotent no-op).
    crossPageBack(sectionId, position) {
        const params = new URLSearchParams(window.location.search);
        const room = params.get('room');
        const player = params.get('player');
        saveState({ active: true, section: sectionId, step: position });
        const query = new URLSearchParams({
            room_id: room || '',
            player_id: player || '',
            creator: '1',
            tutorial: '1',
        });
        window.location.href = `/room?${query.toString()}`;
    },
};

function handleSocketMessage(event) {
    if (typeof event.data !== 'string') return; // binary state updates
    let message;
    try {
        message = JSON.parse(event.data);
    } catch (e) {
        return;
    }
    if (message.type !== 'tutorial_event') return;
    if (message.event === 'role_change') {
        // Roles are otherwise static after initial_state; keep headband colors correct.
        const player = A.getPlayer(message.player_id);
        if (player) player.role = message.role;
        return;
    }
    if (message.event === 'ball_added') {
        // An extra dodgeball: binary updates send it after the balls known so far.
        const state = A.state();
        state.ballsOrder.push(message.ball.id);
        state.gameState.balls[message.ball.id] = message.ball;
        return;
    }
    if (message.event === 'ball_removed') {
        const state = A.state();
        state.ballsOrder = state.ballsOrder.filter((id) => id !== message.ball_id);
        delete state.gameState.balls[message.ball_id];
        return;
    }
    for (const handler of [...eventListeners]) handler(message);
}

// ---- helpers ----

function trainee() {
    return A.getPlayer(A.traineeId());
}

function traineeTeam() {
    const me = trainee();
    return me ? me.team : 0;
}

function teammate(role) {
    const me = trainee();
    if (!me) return null;
    return A.findPlayer((p) => p.id !== me.id && p.team === me.team && p.role === role);
}

function opponent(predicate) {
    const me = trainee();
    if (!me) return null;
    return A.findPlayer((p) => p.team !== me.team && (!predicate || predicate(p)));
}

/** The four runners of the line-up before the game, beside the midline. */
function runnersRect() {
    const config = A.config();
    return config ? A.worldBoxRect(config.PITCH_LENGTH / 2 - 2, 0, config.PITCH_LENGTH / 2 + 2, 9) : null;
}

function ownCenterHoopId() {
    return `hoop_${traineeTeam()}_center`;
}

// The two outer own hoops — the center one is the bubble anchor and is
// highlighted by the anchor ring already.
function ownSideHoopRects() {
    const centerId = ownCenterHoopId();
    return A.findHoops((hoop) => hoop.team === traineeTeam() && hoop.id !== centerId)
        .map((hoop) => A.hoopRect(hoop.id, 1.1))
        .filter(Boolean);
}

function enemyCenterHoopId() {
    return `hoop_${1 - traineeTeam()}_center`;
}

function traineeRect(pad = 1.0) {
    return A.playerRect(A.traineeId(), pad);
}

function volleyballRect() {
    return A.ballRect('volleyball', 0.9);
}

function isDodgeball(ball) {
    return ball.ball_type === 'dodgeball' || ball.ball_type === 'DODGEBALL';
}

function dodgeballRects() {
    return A.findBalls(isDodgeball)
        .map((ball) => A.ballRect(ball.id, 0.9))
        .filter(Boolean);
}

// The server never sends which dodgeball is the assigned third one, so latch
// onto it while it is still the only free one — the enemy beater dumping theirs
// makes a second dodgeball free moments later.
function thirdDodgeballRect(ctx) {
    if (!ctx.thirdDodgeballId) {
        const free = A.findBalls((ball) => isDodgeball(ball) && !ball.holder_id);
        if (free.length === 1) ctx.thirdDodgeballId = free[0].id;
    }
    return ctx.thirdDodgeballId ? A.ballRect(ctx.thirdDodgeballId, 1.0) : null;
}

function thirdDodgeballPosition(ctx) {
    return ctx.thirdDodgeballId ? A.ballPosition(ctx.thirdDodgeballId) : null;
}

// The claim button only exists on screen while claiming is possible; until then
// point at the free dodgeball it would claim.
function claimButtonRect(ctx) {
    const rect = A.domRect('#claimButton');
    if (rect && rect.width > 0 && rect.height > 0) return rect;
    return thirdDodgeballRect(ctx);
}

// A CPU of the given role from the trainee's own line-up (the trainee itself
// stands apart from the row and already wears the yellow ring).
function lineupPlayerRect(role, pad = 1.2) {
    const player = A.findPlayer((p) => p.team === traineeTeam() && p.role === role && p.id !== A.traineeId());
    return player ? A.playerRect(player.id, pad) : null;
}

// Full-height band on the midline, introduced by the delay-of-game step.
function midlineRect() {
    const config = A.config();
    if (!config) return null;
    return A.worldBoxRect(midlineX() - 0.5, 0, midlineX() + 0.5, config.PITCH_WIDTH);
}

// Strip of the touchline closest to the trainee there, introduced by the out-of-bounds step.
function boundaryRect() {
    const config = A.config();
    if (!config) return null;
    return A.worldBoxRect(midlineX() - 8, 0, midlineX() + 8, 1);
}

// The keeper line on the trainee's own half.
function ownKeeperZoneX() {
    const config = A.config();
    if (!config) return null;
    return traineeTeam() === 0 ? config.KEEPER_ZONE_X : config.PITCH_LENGTH - config.KEEPER_ZONE_X;
}

function midlineX() {
    const config = A.config();
    return config ? config.PITCH_LENGTH / 2 : 30;
}

// The trainee's teammate of `role` closest to them (the others sit parked at the edge).
function nearestTeammateRect(role, pad = 1.2) {
    const me = trainee();
    if (!me || !me.position) return null;
    let best = null;
    let bestDistance = Infinity;
    A.findPlayers((p) => p.id !== me.id && p.team === me.team && p.role === role && p.position).forEach((p) => {
        const distance = Math.hypot(p.position.x - me.position.x, p.position.y - me.position.y);
        if (distance < bestDistance) {
            best = p;
            bestDistance = distance;
        }
    });
    return best ? A.playerRect(best.id, pad) : null;
}

// Full-height band on the trainee's own keeper zone line.
function ownKeeperLineRect() {
    const config = A.config();
    const zoneX = ownKeeperZoneX();
    if (!config || zoneX === null) return null;
    return A.worldBoxRect(zoneX - 0.5, 0, zoneX + 0.5, config.PITCH_WIDTH);
}

// ---- cameras ----
// The whole tutorial works from above and with the broadcast camera, and the trainee may switch
// between those two at any time; texts that describe the picture ask broadcastOn(). The third
// camera, through the player's eyes, is only allowed in the camera tour (steps with allCameras):
// elsewhere what a bubble points at would often be out of sight.

function broadcastOn() {
    const view = A.view();
    return Boolean(view && view.isBroadcast());
}

/** 'topdown' | 'broadcast' | 'player': the picture on screen right now. */
function cameraMode() {
    const state = A.state();
    return state ? state.view.mode : 'topdown';
}

/** Direction the 3D camera looks in (rad), whichever of the two it is. */
function cameraYaw() {
    const view = A.view();
    if (!view || !view.is3d()) return 0;
    const ahead = view.screenToPitchDirection(0, -1);
    return Math.atan2(-ahead.x, -ahead.y);
}

function angleBetween(a, b) {
    return Math.abs(Math.atan2(Math.sin(a - b), Math.cos(a - b)));
}

/**
 * The camera tour: starts with the camera that is on, then the trainee switches through the others
 * and back. start: that first camera; seen: those explained so far; skipped: the trainee
 * skipped a switch (or has no 3D), which hides the rest of the tour.
 */
function cameraTour(ctx) {
    // made here if the page was reloaded in the middle of the tour
    if (!ctx.cameraTour) ctx.cameraTour = { start: cameraMode(), seen: new Set([cameraMode()]), skipped: false };
    return ctx.cameraTour;
}

/** Stage the scene of the tour unless it is there already. */
function stageCameraTour(ctx) {
    if (ctx.scenario !== 'camera_demo') ctx.sendScenario('camera_demo');
}

/** Through the player's own eyes there is no trainee to point at: then the camera button. */
function cameraAnchor() {
    return cameraMode() === 'player' ? A.domRect('#viewToggleButton') : traineeRect(1.2);
}

/** What the camera that is on right now shows. */
const CAMERA_TEXTS = {
    topdown: ['The bird\'s eye view: the game from above,', 'with the best overview.'],
    broadcast: ['The broadcast camera! Same pitch, same game,', 'now seen from a seat in the stands.'],
    player: ['Through your player\'s eyes! Down here', 'you only see what is in front of you.'],
};

/** Try out steering and turning; only in a 3D camera, and only once it has been explained. */
function trying3dCamera(ctx) {
    const tour = cameraTour(ctx);
    return !tour.skipped && cameraMode() !== 'topdown' && tour.seen.has(cameraMode());
}

const cameraSteerStep = {
    when: trying3dCamera,
    allCameras: true,
    anchor: () => cameraAnchor(),
    quip: QUIPS.moving,
    text: () => (cameraMode() === 'player'
        ? ['Steer to the left or right and the camera turns', 'with you. Run a curve!']
        : ['Up is still up, right is still right:', 'you steer exactly as before. Take a few steps!']),
    interaction: 'client',
    onEnter: (ctx) => {
        stageCameraTour(ctx);
        ctx.triedCamera = cameraMode();
        ctx.moveAccum = 0;
        ctx.lastPos = null;
        ctx.turnAccum = 0;
        ctx.lastYaw = cameraYaw();
    },
    cancel: (ctx) => cameraMode() !== ctx.triedCamera,
    check: (ctx) => {
        const me = trainee();
        if (!me || !me.position) return false;
        if (ctx.lastPos) {
            const moved = Math.hypot(me.position.x - ctx.lastPos.x, me.position.y - ctx.lastPos.y);
            if (moved < 2) ctx.moveAccum += moved; // more is being placed for the scene
        }
        ctx.lastPos = { x: me.position.x, y: me.position.y };
        const yaw = cameraYaw();
        ctx.turnAccum += angleBetween(yaw, ctx.lastYaw);
        ctx.lastYaw = yaw;
        return ctx.moveAccum > 6 && (cameraMode() !== 'player' || ctx.turnAccum > 0.8);
    },
    hint: { afterMs: 12000, text: (ctx) => {
        if (cameraMode() === 'player') {
            return ctx.isTouch ? 'Push the joystick to the left or right.' : 'Move the mouse to the left or right, or press A or D.';
        }
        return ctx.isTouch ? 'Touch the left side for the joystick, as before.'
            : 'Your player still follows the mouse or WASD/arrows.';
    } },
    success: {
        text: (ctx) => {
            if (cameraMode() !== 'player') return ['Told you. Up on the screen is always up,', 'no matter where the camera stands.'];
            return ctx.isTouch
                ? ['Pull the joystick straight down to run', 'backwards: then the camera does not turn.']
                : ['S runs backwards without turning. To stop,', 'move the mouse to the lower edge.'];
        },
    },
};

const cameraTurnStep = {
    when: trying3dCamera,
    allCameras: true,
    anchor: () => A.domRect('#viewTurnButton'),
    quip: QUIPS.sneaky,
    text: (ctx) => {
        if (cameraMode() === 'player') {
            return ctx.isTouch
                ? ['Lost the ball? Tap ↻ and you turn to it.', 'Drag ↻ to look around.']
                : ['Lost the ball? Click ↻ and you turn to it.', 'Drag with the right button to look around.'];
        }
        return ctx.isTouch
            ? ['Drag the ↻ button to turn the camera', 'all the way around the pitch.']
            : ['Hold the right mouse button and drag', 'to turn the camera around the pitch.'];
    },
    interaction: 'client',
    onEnter: (ctx) => {
        stageCameraTour(ctx);
        ctx.triedCamera = cameraMode();
        ctx.turnStart = A.state().view.yaw;
        // The player camera also turns by steering: there count the uses of ↻ and the right button,
        // which the view announces without a change of the camera.
        ctx.turnUsed = false;
        ctx.onTurnUsed = () => { ctx.turnUsed = true; };
        document.addEventListener('view-changed', ctx.onTurnUsed);
    },
    onLeave: (ctx) => document.removeEventListener('view-changed', ctx.onTurnUsed),
    cancel: (ctx) => cameraMode() !== ctx.triedCamera,
    check: (ctx) => (cameraMode() === 'player'
        ? ctx.turnUsed
        : Math.abs(A.state().view.yaw - ctx.turnStart) > 0.6),
    hint: { afterMs: 12000, text: (ctx) => {
        if (cameraMode() === 'player') return 'The ↻ button is on the right, below 🎥.';
        return ctx.isTouch ? 'Put a finger on ↻ and slide it sideways.' : 'No right button? Drag the ↻ button instead.';
    } },
    success: {
        text: (ctx) => {
            if (cameraMode() === 'player') return ['Eyes on the ball, trainee!', 'That is half of quadball.'];
            return ctx.isTouch ? ['Tap ↻ to turn it back.'] : ['Click ↻ to turn it back.'];
        },
        quip: QUIPS.meow,
    },
};

/** The trainee switches on to a camera they have not seen yet, and then reads about it. */
const cameraSwitchStep = {
    allCameras: true,
    anchor: () => A.domRect('#viewToggleButton'),
    quip: QUIPS.surroundings,
    text: (ctx) => {
        if (cameraTour(ctx).seen.size === 2) {
            return ctx.isTouch
                ? ['There is one more camera.', 'Tap 🎥 to switch!']
                : ['There is one more camera.', 'Press V (or click 🎥) to switch!'];
        }
        return ctx.isTouch
            ? ['Let us look through the next one.', 'Tap 🎥 to switch!']
            : ['Let us look through the next one.', 'Press V (or click 🎥) to switch!'];
    },
    interaction: 'client',
    onEnter: (ctx) => {
        stageCameraTour(ctx);
        cameraTour(ctx).skipped = false;
        ctx.switchedFrom = cameraMode();
    },
    check: (ctx) => {
        const { seen } = cameraTour(ctx);
        // all seen: the trainee came back to this step
        const isNew = seen.size < 3 ? !seen.has(cameraMode()) : cameraMode() !== ctx.switchedFrom;
        if (isNew) seen.add(cameraMode());
        return isNew;
    },
    onLeave: (ctx, result) => {
        if (result === 'done') cameraTour(ctx).seen.add(cameraMode()); // switched on while reading
        else if (result === 'skip-step') cameraTour(ctx).skipped = true;
    },
    hint: { afterMs: 12000, text: 'No 3D on your device? Just skip this step.' },
    success: { text: () => CAMERA_TEXTS[cameraMode()], quip: QUIPS.meow },
};

const cameraTourSteps = [
    {
        id: 'camera_current',
        scenario: 'camera_demo',
        allCameras: true,
        anchor: () => cameraAnchor(),
        quip: QUIPS.surroundings,
        text: () => ({
            topdown: ['There are three cameras. This is the bird\'s', 'eye view: the game from above.'],
            broadcast: ['There are three cameras. This is the broadcast', 'camera: the game from a seat in the stands.'],
            player: ['There are three cameras. This one looks', 'through your player\'s eyes.'],
        }[cameraMode()]),
        interaction: 'next',
        onEnter: (ctx) => { ctx.cameraTour = null; cameraTour(ctx); },
        onLeave: (ctx) => { ctx.cameraTour = null; cameraTour(ctx); }, // maybe switched while reading
    },
    { ...cameraSteerStep, id: 'camera_steer_1' },
    { ...cameraTurnStep, id: 'camera_turn_1' },
    { ...cameraSwitchStep, id: 'camera_switch_1' },
    { ...cameraSteerStep, id: 'camera_steer_2' },
    { ...cameraTurnStep, id: 'camera_turn_2' },
    { ...cameraSwitchStep, id: 'camera_switch_2', when: (ctx) => !cameraTour(ctx).skipped && cameraTour(ctx).seen.size < 3 },
    { ...cameraSteerStep, id: 'camera_steer_3' },
    { ...cameraTurnStep, id: 'camera_turn_3' },
    {
        id: 'camera_back',
        when: (ctx) => !cameraTour(ctx).skipped && cameraMode() !== cameraTour(ctx).start,
        allCameras: true,
        anchor: () => A.domRect('#viewToggleButton'),
        text: (ctx) => (ctx.isTouch
            ? ['Those are all three. Switch once more', 'with 🎥 and you are back at the first.']
            : ['Those are all three. Switch once more', 'with V or 🎥 and you are back at the first.']),
        interaction: 'client',
        onEnter: stageCameraTour,
        check: (ctx) => cameraMode() === cameraTour(ctx).start,
        success: {
            text: (ctx) => (ctx.isTouch
                ? ['🎥 switches whenever you like. Only the', 'view through your eyes waits for real matches.']
                : ['V or 🎥 switches whenever you like. Only the', 'view through your eyes waits for real matches.']),
            quip: QUIPS.meow,
        },
    },
];

// Anchor for the pass step: the ball until the trainee holds it, then the receiver.
function passAnchor() {
    const me = trainee();
    if (me && me.has_ball) {
        const receiver = teammate('chaser');
        if (receiver) return A.playerRect(receiver.id, 1.2);
    }
    return volleyballRect();
}

// ---- sections ----

const sections = [
    {
        id: 'controls',
        steps: [
            {
                id: 'this_is_you',
                scenario: 'idle_all',
                anchor: () => traineeRect(1.2),
                quip: QUIPS.surroundings,
                text: [
                    'See the yellow ring? That is you.', 
                    // 'The white headband marks you as a chaser.'
                ],
                interaction: 'next',
            },
            // {
            //     id: 'keyboard_overview',
            //     when: (ctx) => !ctx.isTouch,
            //     anchor: null,
            //     text: ['Move: mouse or WASD/arrows · Throw: click or Space', 'Fullscreen: F'],
            //     interaction: 'next',
            // },
            {
                id: 'move',
                anchor: () => traineeRect(1.2),
                quip: QUIPS.moving,
                text: (ctx) => ctx.isTouch
                    ? ['Touch the left side of the green pitch — a joystick appears.', 'Take a lap, trainee!']
                    : ['Your player follows the mouse or WASD/arrows.', 'Take a lap, trainee!'],
                interaction: 'client',
                onEnter: (ctx) => { ctx.moveAccum = 0; ctx.lastPos = null; },
                check: (ctx) => {
                    const me = trainee();
                    if (!me || !me.position) return false;
                    if (ctx.lastPos) {
                        const dx = me.position.x - ctx.lastPos.x;
                        const dy = me.position.y - ctx.lastPos.y;
                        ctx.moveAccum += Math.sqrt(dx * dx + dy * dy);
                    }
                    ctx.lastPos = { x: me.position.x, y: me.position.y };
                    return ctx.moveAccum > 8;
                },
                success: {
                    text: ['Smooth moves, trainee!'],
                    quip: QUIPS.meow,
                },
            },
            {
                id: 'own_hoops',
                scenario: 'hoop_blockage_demo',
                anchor: () => A.hoopRect(ownCenterHoopId(), 1.1),
                extraHighlight: () => ownSideHoopRects(),
                quip: QUIPS.must,
                text: ['The yellow rings are OUR hoops.', 'Try walking straight through one!'],
                interaction: 'server',
                hint: { afterMs: 15000, text: 'Head right at a hoop — something will stop you.' },
                success: {
                    text: ['Bounced off an invisible wall! Chasers may', 'never block their own hoops from both sides.'],
                },
            },
            {
                id: 'pass',
                scenario: 'pass_practice',
                anchor: () => passAnchor(),
                // the bars only show while a throw charges: point at their place once there is a ball to throw
                extraHighlight: () => {
                    const me = trainee();
                    return me && me.has_ball ? A.throwBarRect() : null;
                },
                quip: QUIPS.paws,
                text: ['See the ball? Walk into it to grab it.', 'Then you will pass it to your teammate.'],
                interaction: 'server',
                progressUpdates: {
                    ball_in_hand: {
                        text: (ctx) => ctx.isTouch
                            ? ['Face your teammate, hold the right side, let go to', 'throw. The longer you hold, the harder the throw!']
                            : ['Face your teammate, hold click (or Space), let go to', 'throw. The longer you hold, the harder the throw!'],
                        hint: 'The blue bar at the bottom shows the power. Once it is full, the throw happens by itself.',
                    },
                    retry: { hint: 'Out of bounds! Try again.' },
                    scored: { hint: "Nice goal trainee, but let's pass first." },
                    own_goal: { hint: 'Oops not in your own hoops. Pass to your team mate!' },
                },
                success: {
                    text: ['Caught! Teamwork makes the wild work.'],
                },
            },
            {
                id: 'throw_strength',
                scenario: 'throw_strength_practice',
                // the blue bar only shows while a throw charges: point at its place
                anchor: () => A.throwBarRect(),
                quip: QUIPS.paws,
                text: (ctx) => ctx.isTouch
                    ? ['This blue bar shows your throw strength.', 'Run, then tap the right side: a soft throw!']
                    : ['This blue bar shows your throw strength.', 'Run, then click (or tap Space): a soft throw!'],
                interaction: 'server',
                progressUpdates: {
                    retry: { hint: 'Out of bounds! Stay on the pitch and try again.' },
                    dropped: { hint: 'Dropped! The ball flies where you run, so keep moving as you throw.' },
                    too_hard: { hint: 'That was a hard one. Let go sooner, before the bar is half full.' },
                    soft_done: {
                        text: (ctx) => ctx.isTouch
                            ? ['Soft: only a bit of blue. Now hold', 'the right side until the bar is full!']
                            : ['Soft: only a bit of blue. Now hold', 'click (or Space) until the bar is full!'],
                        hint: 'You get the ball back in a moment. A full bar throws by itself.',
                    },
                    too_soft: { hint: 'Not full yet. Keep holding until the ball leaves by itself.' },
                },
                success: {
                    text: ['Full power! Soft for near, hard for far.', 'You aim when you let go, not when you press.'],
                    quip: QUIPS.meow,
                },
            },
            {
                id: 'score',
                scenario: 'scoring_practice',
                anchor: () => A.hoopRect(enemyCenterHoopId(), 2.0),
                text: ['Throw or carry the ball through a hoop!', 'Any of the three counts.'],
                interaction: 'server',
                hint: { afterMs: 1500, text: 'Hold longer for a harder throw. A full blue bar throws by itself.' },
                progressUpdates: {
                    retry: { hint: 'Out of bounds! Try again.' },
                },
                success: {
                    text: ['GOOOAL! Ten points for us.'],
                    quip: QUIPS.meow,
                },
            },
            {
                id: 'score_behind',
                scenario: 'scoring_behind_practice',
                anchor: () => A.hoopRect(enemyCenterHoopId(), 2.0),
                quip: QUIPS.sneaky,
                text: ['Now you are behind the hoops.', 'Score again — from this side!'],
                interaction: 'server',
                hint: { afterMs: 20000, text: 'Hoops work both ways: just go through it again.' },
                progressUpdates: {
                    retry: { hint: 'Out of bounds! Try again.' },
                },
                success: {
                    text: ['Both sides count! Attack from wherever', 'the defenders are not looking.'],
                },
            },
            {
                id: 'pitch_scorebug',
                anchor: () => A.domRect('.game-ui .scorebug'),
                text: ['Look up: your goals are on the board.', 'Time and score — the higher score wins.'],
                interaction: 'next',
            },
            {
                id: 'tackle',
                scenario: 'tackle_practice',
                anchor: () => {
                    const carrier = opponent((p) => p.has_ball);
                    return carrier ? A.playerRect(carrier.id, 1.2) : null;
                },
                quip: QUIPS.must,
                text: (ctx) => ctx.isTouch
                    ? ['That one stole our ball! Touch the carrier', 'and tap the right side to tackle.']
                    : ['That one stole our ball! Touch the carrier', 'and press space to tackle.'],
                interaction: 'server',
                hint: { afterMs: 20000, text: 'You must be in contact with the carrier when you tackle.' },
                success: {
                    text: ['Flattened! Tackling stops carriers cold.'],
                },
            },
            {
                id: 'stalled_volleyball',
                scenario: 'stalled_demo',
                anchor: () => {
                    const carrier = opponent((p) => p.has_ball);
                    return carrier ? A.playerRect(carrier.id, 1.2) : volleyballRect();
                },
                quip: QUIPS.must,
                text: (ctx) => ctx.isTouch
                    ? ['Now do not let go: touch the carrier and', 'hold the right side to keep tackling.']
                    : ['Now do not let go: touch the carrier and', 'hold space to keep tackling.'],
                interaction: 'server',
                hint: { afterMs: 20000, text: (ctx) => (ctx.isTouch
                    ? 'Stay in contact and keep holding, or the count resets.'
                    : 'Stay in contact and hold space, or the count resets.') },
                progressUpdates: {
                    countdown: {
                        text: ['See the countdown? At zero the stalled ball goes', 'to the closest opponent chaser or keeper: you!'],
                        anchor: () => volleyballRect(),
                    },
                },
                success: {
                    text: ['Stalled ball! Tackled for 10 seconds,', 'the carrier has to give it up.'],
                    quip: QUIPS.meow,
                },
            },
            {
                id: 'claim',
                scenario: 'claim_practice',
                anchor: (ctx) => claimButtonRect(ctx),
                cameraTarget: thirdDodgeballPosition,
                extraHighlight: (ctx) => thirdDodgeballRect(ctx),
                quip: QUIPS.betting,
                text: (ctx) => ctx.isTouch
                    ? ['They hold both dodgeballs: the free one is ours.', 'Tap CLAIM to call dibs on it!']
                    : ['They hold both dodgeballs: the free one is ours.', 'Press C (or click CLAIM) to call dibs!'],
                interaction: 'server',
                onEnter: (ctx) => { ctx.thirdDodgeballId = null; },
                hint: { afterMs: 15000, text: (ctx) => (ctx.isTouch
                    ? 'The pulsing CLAIM button sits bottom right.'
                    : 'Press C — the pulsing CLAIM button is bottom right.') },
                progressUpdates: {
                    claiming: {
                        text: ['Claimed! You now run there on autopilot', 'until the ball is in your hands.'],
                        anchor: (ctx) => thirdDodgeballRect(ctx),
                    },
                    walked: { hint: 'Use CLAIM this time instead of walking there.' },
                },
                success: {
                    text: ['Got it! Claiming is the fast lane', 'to the third dodgeball.'],
                    quip: QUIPS.meow,
                },
            },
            {
                id: 'fullscreen',
                anchor: (ctx) => (ctx.isTouch ? null : A.domRect('#fullscreenButton')),
                text: (ctx) => ctx.isTouch
                    ? ['Double-tap the right side of the pitch', 'to go fullscreen (and back).']
                    : ['Go fullscreen: press F', 'or use this button.'],
                interaction: 'client',
                check: () => {
                    const state = A.state();
                    return Boolean(document.fullscreenElement || (state && state.fullscreen.isFullscreen));
                },
                hint: { afterMs: 12000, text: 'Not working on your device? Just skip this step.' },
                success: {
                    text: ['Big pitch, big dreams.'],
                },
            },
            ...cameraTourSteps,
            {
                // Switching is refused in all other steps (the forbidden sign shows on
                // the buttons); only this scenario and free play unlock it.
                scenario: 'player_switch_demo',
                anchor: () => A.domRect('#switchSamePositionButton'),
                extraHighlight: () => [A.domRect('#switchNextPositionButton')].filter(Boolean),
                quip: QUIPS.stepByStep,
                text: (ctx) => ctx.isTouch
                    ? ['You command the whole team. Tap ⇆ for another', 'chaser, ⇅ for another position.']
                    : ['You command the whole team. Q (or ⇆) takes another', 'chaser, E (or ⇅) another position.'],
                interaction: 'client',
                onEnter: (ctx) => { ctx.switchStartId = A.traineeId(); },
                check: (ctx) => Boolean(A.traineeId()) && A.traineeId() !== ctx.switchStartId,
                hint: { afterMs: 15000, text: 'Watch the yellow ring — it jumps to whoever you take over.' },
                success: {
                    text: ['The ring follows you, and the teammate', 'you left goes back to the AI.'],
                    quip: QUIPS.meow,
                },
            },
        ],
    },
    {
        // the start of every game, from the line-up to "Sticks up!"
        id: 'startup',
        steps: [
            {
                id: 'startup_lineup',
                scenario: 'startup_lineup',
                anchor: () => runnersRect(),
                quip: QUIPS.surroundings,
                text: ['Every match starts on this sideline. At the midline:', 'the runners for the volleyball and the dodgeball.'],
                interaction: 'next',
                hint: { afterMs: 1, text: "One more player per team starts in the opponents' half, all others in their own." },
            },
            {
                id: 'startup_practice',
                scenario: 'startup_practice',
                anchor: () => traineeRect(1.2),
                quip: QUIPS.stepByStep,
                text: ['Now for real! The two players starting in the', "opponents' half choose their positions first."],
                interaction: 'server',
                progressUpdates: {
                    remaining: { text: ['Your turn! Pick a spot where the line is green', 'and confirm it.'] },
                    position_set: { text: ['Good spot, and it is yours now.', 'The others get ready too.'] },
                    ready_0: { text: ['The referee asks both teams if they are ready.', 'Yours is asked first: answer!'] },
                    ready_1: { text: ['Now the other team …', 'Get ready to run!'] },
                    sticks_down: { text: ['Listen to the referee: nobody moves', 'before "Sticks up!".'] },
                },
                success: {
                    text: ['And off they go! From "Sticks up!" on', 'the clock runs and everything counts.'],
                    quip: QUIPS.meow,
                },
            },
        ],
    },
    {
        id: 'rules',
        steps: [
            {
                id: 'lineup_headbands',
                // This scenario puts the flag seeker phase on pitch, so all four
                // positions — seekers included — are visible at once.
                scenario: 'lineup_all_positions',
                anchor: () => lineupPlayerRect('chaser'),
                extraHighlight: () => [
                    lineupPlayerRect('keeper'),
                    lineupPlayerRect('beater'),
                    lineupPlayerRect('seeker'),
                ].filter(Boolean),
                quip: QUIPS.stepByStep,
                text: () => (broadcastOn()
                    ? ['See the colored headbands around their heads?', 'Each position has one color.']
                    : ['Now you see the small rectangular headbands.', 'Each position has one color.']),
                interaction: 'next',
            },
            {
                id: 'lineup_chasers',
                anchor: () => volleyballRect(),
                text: ['White band: chasers — they score goals.', '3 chasers per team, 1 pale volleyball for all.'],
                interaction: 'next',
            },
            {
                id: 'lineup_beaters',
                anchor: () => dodgeballRects()[0] || null,
                extraHighlight: () => dodgeballRects().slice(1),
                text: ['Black band: beaters — they throw dodgeballs.', '2 beaters per team, 3 red dodgeballs in total.'],
                interaction: 'next',
            },
            {
                id: 'beat_practice',
                scenario: 'beat_practice',
                anchor: () => {
                    const me = trainee();
                    if (me && !me.has_ball) {
                        const target = opponent((p) => p.role === 'chaser' && !p.is_knocked_out);
                        if (target) return A.playerRect(target.id, 1.2);
                    }
                    return traineeRect(1.2);
                },
                quip: QUIPS.must,
                text: (ctx) => ctx.isTouch
                    ? ['You are a beater now — black band, dodgeball!', 'Face the strolling chaser and tap to throw.']
                    : ['You are a beater now — black band, dodgeball!', 'Face the strolling chaser and click to throw.'],
                interaction: 'server',
                hint: { afterMs: 20000, text: 'Keep pointing at your target until the ball leaves.' },
                progressUpdates: {
                    retry: { hint: 'Out of bounds! Try again.' },
                },
                success: {
                    text: ['Bullseye! They are off stick — knocked out.'],
                    quip: QUIPS.meow,
                },
                
            },
            {
                id: 'get_beaten',
                scenario: 'get_beaten',
                anchor: () => traineeRect(1.2),
                quip: QUIPS.paws,
                text: ['Fair is fair: their beater hunts YOU now.', 'Try to dodge!'],
                interaction: 'server',
                // One more beater joins every 8 seconds of dodging (DODGE_WAVE_SECONDS_REAL in
                // tutorial_director.py), until all six opponents are after the trainee.
                progressUpdates: {
                    dodged_1: { text: ['Nice dodging, trainee! Too easy for you?', 'Here comes a second beater.'], quip: QUIPS.meow },
                    dodged_2: { text: ['Still standing? You move like a lynx!', 'Beater number three wants a try.'], quip: QUIPS.moving },
                    dodged_3: { text: ['Incredible reflexes, trainee!', 'Even their chasers grab dodgeballs now: four!'], quip: QUIPS.meow },
                    dodged_4: { text: ['Are you made of smoke? I am so proud!', 'Five of them are after you now.'], quip: QUIPS.moving },
                    dodged_5: { text: ['A dodging legend! Now their whole team', 'hunts you: six dodgeballs!'], quip: QUIPS.meow },
                    dodged_all: { text: ['Nobody can touch you! I have no one left to', 'send. You may let them hit you, legend.'], quip: QUIPS.meow },
                    knocked_out: {
                        text: ['Beaten! You drop everything you hold.', 'You auto-jog to your center hoop to recover.'],
                        anchor: () => A.hoopRect(ownCenterHoopId(), 2.0),
                    },
                },
                success: {
                    text: ['Back on stick! Touching your hoop', 'brings you back into the game.'],
                },
            },
            {
                id: 'lineup_keeper',
                scenario: 'lineup',
                anchor: () => lineupPlayerRect('keeper'),
                quip: QUIPS.stepByStep,
                text: ['Green headband: the keeper.', 'A chaser with superpowers.'],
                interaction: 'next',
            },
            {
                id: 'pitch_keeper_lines',
                anchor: () => ownKeeperLineRect(),
                text: ['Behind this line lies keeper territory.', 'In their zone, keepers shrug off dodgeballs.'],
                interaction: 'next',
            },
            {
                id: 'keeper_immunity',
                scenario: 'keeper_immunity_demo',
                anchor: () => traineeRect(1.2),
                quip: QUIPS.paws,
                text: ['You are the keeper now — green band!', 'See the shield: in your zone, those beats bounce off.'],
                interaction: 'next',
            },
            {
                id: 'goal_restart',
                scenario: 'goal_restart_demo',
                anchor: () => {
                    const carrier = opponent((p) => p.has_ball);
                    return carrier ? A.playerRect(carrier.id, 1.2) : volleyballRect();
                },
                text: ['Still keeping — now mind the hoops.', 'Watch them attack…'],
                interaction: 'server',
                progressUpdates: {
                    goal_scored: {
                        text: ['Goal against us! The ball is dead now.', 'Only you may pick it up — but it is auto-fetch!'],
                        anchor: () => volleyballRect(),
                    },
                },
                success: {
                    text: ['Ball is alive again — that is the restart.', 'The keeper carries it back into play.'],
                },
            },
            {
                id: 'protected_keeper',
                scenario: 'protected_keeper_demo',
                anchor: () => traineeRect(1.2),
                quip: QUIPS.must,
                text: ['Ball in hand, in your zone, your first touch', 'since they had it: you are a protected keeper!'],
                interaction: 'server',
                hint: { afterMs: 20000, text: (ctx) => (ctx.isTouch
                    ? 'Face your chaser and tap the right side to pass.'
                    : 'Face your chaser and click (or Space) to pass.') },
                progressUpdates: {
                    tackle_blocked: {
                        text: ['See? Their tackles cannot stop you.', 'Now pass to your chaser.'],
                        anchor: () => nearestTeammateRect('chaser'),
                    },
                    retry: { hint: 'They got the ball — try again, and pass away from them.' },
                },
                success: {
                    text: ['Only your first touch is protected, and only in', 'your zone. Get it back later and you can be tackled.'],
                },
            },
            {
                id: 'seekers',
                // Puts the flag seeker phase on pitch and hands the trainee the seeker. The flag
                // cannot be caught before the flag_catch step asks for it.
                scenario: 'flag_catch_intro',
                cameraTarget: A.flagRunnerPosition,
                anchor: () => traineeRect(1.2),
                quip: QUIPS.stepByStep,
                text: ['The last band is yellow: the seeker — you.', 'Seekers only join late in the match.'],
                interaction: 'next',
            },
            {
                id: 'flag_runner',
                // Same scene as the step before; staged again only when coming back from the catch (or a reload).
                onEnter: (ctx) => { if (ctx.scenario !== 'flag_catch_intro') ctx.sendScenario('flag_catch_intro'); },
                anchor: () => A.flagRunnerRect(1.4),
                cameraTarget: A.flagRunnerPosition,
                quip: QUIPS.surroundings,
                text: () => (broadcastOn()
                    ? ['The one in yellow is the flag runner: a referee', 'with the flag, a sock hanging at the back.']
                    : ['That yellow circle is the flag runner —', 'a referee running with the flag.']),
                interaction: 'next',
            },
            {
                id: 'flag_catch',
                // Stages the scene anew, now with a flag that can be caught.
                scenario: 'flag_catch_practice',
                anchor: () => A.flagRunnerRect(1.4),
                cameraTarget: A.flagRunnerPosition,
                quip: QUIPS.betting,
                text: ['Touch the runner and stay glued to them.', 'Hang on long enough and luck does the rest.'],
                interaction: 'server',
                hint: { afterMs: 20000, text: 'They swerve away from seekers — chase, do not just aim where they are.' },
                success: {
                    text: ['Caught! 3 points, and the seekers and the', 'runner leave the pitch. That ends a real match.'],
                    quip: QUIPS.meow,
                },
            },
            {
                id: 'delay_of_game',
                scenario: 'delay_demo',
                anchor: () => midlineRect(),
                quip: QUIPS.surroundings,
                text: ['The midline splits the pitch. Stand still and watch…'],
                interaction: 'server',
                progressUpdates: {
                    delay_ticking: {
                        text: ['See the clock? That is delay of game.', 'Move it, trainee — cross the midline!'],
                        quip: QUIPS.moving,
                    },
                },
                success: {
                    text: (ctx) => (ctx.outcome === 'turnover'
                        ? ['Too slow — the referee handed the ball', 'to the other team. That is a delay turnover!']
                        : ['That is hustle! Keep the game flowing', 'or the referee takes the ball away.']),
                    quip: (ctx) => (ctx.outcome === 'turnover' ? QUIPS.moving : undefined),
                },
            },
            {
                id: 'reset',
                scenario: 'reset_demo',
                anchor: () => midlineRect(),
                quip: QUIPS.stepByStep,
                text: ['Carrying or throwing the ball back over the midline', 'or into your keeper zone is a reset. Try it!'],
                interaction: 'server',
                hint: { afterMs: 20000, text: 'Run back toward your own hoops until you are fully across the midline.' },
                progressUpdates: {
                    reset_used: {
                        text: ['Reset used! One per possession of your team.', 'Mischief: now run into your keeper zone.'],
                        anchor: () => ownKeeperLineRect(),
                    },
                    retry: { hint: 'Keep the ball on the pitch — try again.' },
                },
                success: {
                    text: ['Illegal reset: the second one is a turnover.', 'Spend your one reset wisely.'],
                    quip: QUIPS.meow,
                },
            },
            {
                id: 'out_of_bounds',
                scenario: 'oob_demo',
                anchor: () => boundaryRect(),
                extraHighlight: () => volleyballRect(),
                text: ['The dark red frame is the boundary.', 'Mischief: throw the ball over the closest line!'],
                interaction: 'server',
                hint: { afterMs: 15000, text: 'Face the closest red line and throw.' },
                success: {
                    text: ['Out! They inbound and you cannot come to close.', 'Only volleyballs are inbounded, never dodgeballs.'],
                },
            },
            {
                id: 'third_dodgeball',
                scenario: 'third_dodgeball_demo',
                cameraTarget: thirdDodgeballPosition,
                anchor: (ctx) => thirdDodgeballRect(ctx),
                quip: QUIPS.must,
                text: ['You are a beater. They hold both dodgeballs,', 'so the free one is ours. Watch them anyway…'],
                interaction: 'server',
                onEnter: (ctx) => { ctx.thirdDodgeballId = null; },
                progressUpdates: {
                    ball_dumped: {
                        text: ['That was no beat.', 'Only a real beat earns the third ball.'],
                    },
                    retry: { hint: 'You picked it up — leave it and let them foul.' },
                },
                success: {
                    text: ['3rd DodgeballInterference! Back to hoops', 'for them, and ball turnovers to us.'],
                    quip: QUIPS.meow,
                },
            },
            {
                id: 'claim_rules',
                scenario: 'claim_rules_demo',
                cameraTarget: thirdDodgeballPosition,
                anchor: (ctx) => thirdDodgeballRect(ctx),
                quip: QUIPS.must,
                text: ['A claiming beater cannot be beaten, and', 'other beaters must make way. Claim it!'],
                interaction: 'server',
                onEnter: (ctx) => { ctx.thirdDodgeballId = null; },
                hint: { afterMs: 15000, text: (ctx) => (ctx.isTouch ? 'Tap CLAIM, bottom right.' : 'Press C to claim.') },
                progressUpdates: {
                    claiming: {
                        text: ['See your shield? Their beats bounce off,', 'and the blocker gets pushed aside.'],
                        anchor: () => traineeRect(1.2),
                    },
                    walked: { hint: 'Claim first: walking in leaves you unprotected.' },
                    knocked_out: { hint: 'Beaten! Claim first, the claim makes you immune.' },
                },
                success: {
                    text: ['The claim ends once you hold the ball,', 'or when there is no third dodgeball anymore.'],
                },
            },
            {
                id: 'graduation',
                hero: true,
                scenario: 'idle_all',
                quip: QUIPS.essentials,
                text: ['You have earned your headband, trainee.', 'Now go make this lynx proud!'],
                interaction: 'buttons',
                onEnter: (ctx) => { ctx.choice = null; },
                onSkip: (ctx) => { ctx.choice = 'tutorial_room'; },
                buttons: (ctx, finish) => [
                    {
                        label: '🐾 Free play',
                        onClick: () => {
                            ctx.choice = FREE_PLAY;
                            finish('done');
                        },
                    },
                    {
                        label: 'Back to the tutorial room',
                        kind: 'secondary',
                        onClick: () => {
                            ctx.choice = 'tutorial_room';
                            finish('done');
                        },
                    },
                ],
            },
        ],
    },
];

// ---- bootstrap: wait for the game client to be ready ----

function whenReady(callback) {
    const timer = setInterval(() => {
        const state = A.state();
        if (A.gameReady() && state.gameSocket && state.gameSocket.readyState === WebSocket.OPEN) {
            clearInterval(timer);
            callback();
        }
    }, 200);
}

/** A normal match in the tutorial room, without any bubbles. */
function startFreePlay() {
    context.onStepEnter({}); // ends the player's eyes view of the camera tour
    context.setCameraTarget(null);
    context.sendScenario('free_play');
    clearState();
    clearAll();
}

whenReady(() => {
    const state = A.state();
    context.isTouch = state.isTouchDevice;
    state.gameSocket.addEventListener('message', handleSocketMessage);
    const partId = currentPart();
    if ((loadState() || {}).section === FREE_PLAY) {
        // chosen after a part that is not played on this page
        startFreePlay();
        return;
    }
    runSections(sections, context).then(async (result) => {
        if (result === 'finished') {
            // The graduation card, last step of the rules, asks the same.
            if ((context.choice || await askWhatNext(partId)) === FREE_PLAY) startFreePlay();
            else returnToTutorialRoom(partId, true);
            return;
        }
        if (result === 'exit' && partId !== COMPLETE) {
            returnToTutorialRoom(partId, false);
            return;
        }
        // Do not wipe saved progress when we are navigating back to the room page.
        if (result !== 'navigating') {
            clearState();
            clearAll();
        }
    });
});
