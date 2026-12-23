// Game-page tutorial: Section 3 (controls) + Section 4 (rules).
// Talks to the server's TutorialDirector via {type:'tutorial_step'} messages
// and listens for tutorial_event messages (success / progress / role_change / ball_added / ball_removed).

import { runSections, clearState, saveState } from './engine.js';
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
    // The broadcast camera pans with the play; the bird's eye view stands still.
    isCameraMoving: () => broadcastOn(),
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

// ---- broadcast camera ----
// The whole tutorial works in either view and the trainee may switch at any time; texts that
// describe the picture ask broadcastOn(). These steps introduce the second camera.

function broadcastOn() {
    const view = A.view();
    return Boolean(view && view.isBroadcast());
}

function cameraTurn() {
    const state = A.state();
    return state ? state.view.yaw : 0;
}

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
            {
                // Keyboard: the trainee switches the camera with V themselves.
                id: 'broadcast_camera',
                when: (ctx) => !ctx.isTouch && !broadcastOn(),
                scenario: 'camera_demo',
                anchor: () => traineeRect(1.2),
                quip: QUIPS.surroundings,
                text: ['There is a second camera, trainee.', 'Press V (or 🎥) to watch from the sideline!'],
                interaction: 'client',
                onEnter: (ctx) => { ctx.cameraDemo = true; },
                check: () => broadcastOn(),
                hint: { afterMs: 12000, text: 'No 3D on your device? Just skip this step.' },
                success: {
                    text: ['The broadcast camera! Same pitch, same game,', 'now seen from a seat in the stands.'],
                    quip: QUIPS.meow,
                },
            },
            {
                // Touch: no V key, so the bubble brings a button.
                id: 'broadcast_camera_touch',
                when: (ctx) => ctx.isTouch && !broadcastOn(),
                scenario: 'camera_demo',
                anchor: () => traineeRect(1.2),
                quip: QUIPS.surroundings,
                text: ['There is a second camera, trainee:', 'the broadcast view from the sideline.'],
                interaction: 'buttons',
                onEnter: (ctx) => { ctx.cameraDemo = true; },
                buttons: (ctx, finish) => [{
                    label: '🎥 Show me',
                    // Without WebGL the view stays as it is: skip, the next step is hidden then.
                    onClick: () => A.view().setBroadcast(true)
                        .then((on) => finish(on ? 'done' : 'skip-step')),
                }],
                check: () => broadcastOn(),
                success: {
                    text: ['The broadcast camera! Same pitch, same game,', 'now seen from a seat in the stands.'],
                    quip: QUIPS.meow,
                },
            },
            {
                // Only while the broadcast camera is on (skipped steps and devices without 3D pass by).
                id: 'broadcast_move',
                when: () => broadcastOn(),
                anchor: () => traineeRect(1.2),
                quip: QUIPS.moving,
                text: ['Up is still up, right is still right:', 'you steer exactly as before. Take a few steps!'],
                interaction: 'client',
                onEnter: (ctx) => {
                    ctx.moveAccum = 0;
                    ctx.lastPos = null;
                    // whoever came here with the camera already on skipped the step that sets the scene
                    if (!ctx.cameraDemo) ctx.sendScenario('camera_demo');
                },
                onLeave: (ctx) => { ctx.cameraDemo = false; },
                check: (ctx) => {
                    const me = trainee();
                    if (!me || !me.position) return false;
                    if (ctx.lastPos) {
                        const moved = Math.hypot(me.position.x - ctx.lastPos.x, me.position.y - ctx.lastPos.y);
                        if (moved < 2) ctx.moveAccum += moved; // more is being placed for the scene
                    }
                    ctx.lastPos = { x: me.position.x, y: me.position.y };
                    return ctx.moveAccum > 6;
                },
                hint: { afterMs: 12000, text: (ctx) => (ctx.isTouch
                    ? 'Touch the left side for the joystick, as before.'
                    : 'Your player still follows the mouse or WASD/arrows.') },
                success: {
                    text: ['Told you. Up on the screen is always up,', 'no matter where the camera stands.'],
                },
            },
            {
                id: 'broadcast_turn',
                when: () => broadcastOn(),
                anchor: () => A.domRect('#viewTurnButton'),
                quip: QUIPS.sneaky,
                text: (ctx) => ctx.isTouch
                    ? ['Drag the ↻ button to turn the camera', 'all the way around the pitch.']
                    : ['Hold the right mouse button and drag', 'to turn the camera around the pitch.'],
                interaction: 'client',
                onEnter: (ctx) => { ctx.turnStart = cameraTurn(); },
                check: (ctx) => Math.abs(cameraTurn() - ctx.turnStart) > 0.6,
                hint: { afterMs: 12000, text: (ctx) => (ctx.isTouch
                    ? 'Put a finger on ↻ and slide it sideways.'
                    : 'No right button? Drag the ↻ button instead.') },
                success: {
                    text: (ctx) => (ctx.isTouch
                        ? ['Tap ↻ to turn it back. 🎥 switches cameras', 'whenever you like, also in this training.']
                        : ['Click ↻ to turn it back. V or 🎥 switches', 'cameras whenever you like, also in this training.']),
                    quip: QUIPS.meow,
                },
            },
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
                hint: { afterMs: 20000, text: 'Lead your target a little — they keep walking.' },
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
                buttons: (ctx, finish) => [
                    {
                        label: '🐾 Free play',
                        onClick: () => {
                            ctx.sendScenario('free_play');
                            finish('done');
                        },
                    },
                    {
                        label: 'Back to lobby',
                        kind: 'secondary',
                        onClick: () => {
                            clearState();
                            window.location.href = '/';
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

whenReady(() => {
    const state = A.state();
    context.isTouch = state.isTouchDevice;
    state.gameSocket.addEventListener('message', handleSocketMessage);
    runSections(sections, context).then((result) => {
        // Do not wipe saved progress when we are navigating back to the room page.
        if (result !== 'navigating') {
            clearState();
            clearAll();
        }
    });
});
