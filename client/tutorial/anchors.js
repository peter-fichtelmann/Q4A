// Anchor resolvers for the game page: convert world coordinates (meters) to
// viewport pixel rects using the same transform as the game renderer
// (GameClient.View: the top-down picture or one of the 3D cameras).
// All functions return null when the required state is unavailable.

function GC() {
    return window.GameClient || null;
}

export function gameReady() {
    const gc = GC();
    return Boolean(gc && gc.State && gc.State.gameState && gc.State.canvas);
}

// Head height of a standing player, in meters above the pitch. Only the 3D cameras
// see height; in the top-down view everything sits on its pitch position.
const HEAD_HEIGHT = 1.8;

/**
 * An entity where it is drawn right now: the renderer predicts and smooths positions, and
 * boxes placed from the raw server state would trail behind the picture.
 */
function drawn(group, id) {
    const { State } = GC();
    const shown = State.renderState && State.renderState[group];
    const received = State.gameState[group];
    if (id === undefined) return shown || received || null;
    return (shown && shown[id]) || (received && received[id]) || null;
}

/** Viewport pixel of a world point, `height` meters above the pitch. */
function toViewport(wx, wy, height = 0) {
    const { View, State } = GC();
    const rect = State.canvas.getBoundingClientRect();
    const screen = View.worldToScreen(wx, wy, height);
    return { x: screen.x + rect.left, y: screen.y + rect.top };
}

/** Rect around a world point (optionally `height` meters up) with a radius in meters. */
export function worldRect(wx, wy, radiusMeters = 1, height = 0) {
    if (!gameReady()) return null;
    const { x, y } = toViewport(wx, wy, height);
    const r = Math.max(10, radiusMeters * GC().View.pxPerMeterAt(wx, wy));
    return { left: x - r, top: y - r, width: r * 2, height: r * 2 };
}

/** Smallest rect around viewport points, `margin` pixels wider on every side. */
function rectAround(points, margin = 0) {
    const xs = points.map((p) => p.x);
    const ys = points.map((p) => p.y);
    const left = Math.min(...xs) - margin;
    const top = Math.min(...ys) - margin;
    return { left, top, width: Math.max(...xs) + margin - left, height: Math.max(...ys) + margin - top };
}

/** The part of a convex polygon inside a rect (viewport points); empty when it is all outside. */
function clipPolygon(points, rect) {
    const edges = [
        { inside: (p) => p.x - rect.left },
        { inside: (p) => rect.left + rect.width - p.x },
        { inside: (p) => p.y - rect.top },
        { inside: (p) => rect.top + rect.height - p.y },
    ];
    let result = points;
    for (const { inside } of edges) {
        const kept = [];
        result.forEach((p, i) => {
            const q = result[(i + 1) % result.length];
            const a = inside(p);
            const b = inside(q);
            if (a >= 0) kept.push(p);
            if ((a >= 0) !== (b >= 0)) kept.push({ x: p.x + (q.x - p.x) * a / (a - b), y: p.y + (q.y - p.y) * a / (a - b) });
        });
        result = kept;
    }
    return result;
}

/**
 * Rect spanning a world-coordinate box (x0,y0)..(x1,y1).
 * Through a 3D camera a box on the grass is a slanted quad: then the rect carries its
 * visible outline as `polygon`, which the highlight draws and the bubble keeps clear of.
 */
export function worldBoxRect(x0, y0, x1, y1) {
    if (!gameReady()) return null;
    const corners = [toViewport(x0, y0), toViewport(x1, y0), toViewport(x1, y1), toViewport(x0, y1)];
    if (!GC().View.is3d()) return rectAround(corners);
    const canvas = GC().State.canvas.getBoundingClientRect();
    const visible = clipPolygon(corners, canvas);
    if (visible.length < 3) return rectAround(corners);
    return { ...rectAround(visible), polygon: visible };
}

/** Rect around somebody standing at a world point, from the feet to `top` meters. */
function bodyRect(position, padMeters, top = HEAD_HEIGHT) {
    const { View } = GC();
    if (!View.is3d()) return worldRect(position.x, position.y, padMeters);
    const scale = View.pxPerMeterAt(position.x, position.y);
    const rect = rectAround([toViewport(position.x, position.y), toViewport(position.x, position.y, top)]);
    // The pads are meant for the circles of the top-down view (radius 0.4 m).
    const side = Math.max(12, 0.6 * padMeters * scale);
    const margin = Math.max(4, 0.25 * padMeters * scale);
    return { left: rect.left - side, top: rect.top - margin, width: rect.width + 2 * side, height: rect.height + 2 * margin };
}

export function config() {
    return gameReady() ? GC().Config : null;
}

export function state() {
    return gameReady() ? GC().State : null;
}

/** The view module: which picture is on screen (one of its VIEW_MODES) and how to switch it. */
export function view() {
    return gameReady() ? GC().View : null;
}

export function traineeId() {
    return gameReady() ? GC().State.localPlayerId : null;
}

export function getPlayer(playerId) {
    if (!gameReady() || !playerId) return null;
    return GC().State.gameState.players[playerId] || null;
}

export function findPlayer(predicate) {
    if (!gameReady()) return null;
    const players = GC().State.gameState.players || {};
    for (const id of Object.keys(players)) {
        if (predicate(players[id])) return players[id];
    }
    return null;
}

export function findPlayers(predicate) {
    if (!gameReady()) return [];
    const players = GC().State.gameState.players || {};
    return Object.values(players).filter(predicate);
}

/** Null for the player through whose eyes the camera looks: they are not in the picture. */
export function playerRect(playerId, padMeters = 1.0) {
    if (!gameReady() || !playerId) return null;
    const { view: shown } = GC().State;
    if (shown.mode === 'player' && shown.followId === playerId) return null;
    const player = drawn('players', playerId);
    if (!player || !player.position) return null;
    // an immune player's shield icon floats over the head
    return bodyRect(player.position, padMeters, player.dodgeball_immunity ? GC().View.nameHeight(player) : HEAD_HEIGHT);
}

export function getBall(ballId) {
    if (!gameReady()) return null;
    return GC().State.gameState.balls[ballId] || null;
}

export function ballRect(ballId, padMeters = 0.8) {
    if (!gameReady()) return null;
    const ball = drawn('balls', ballId);
    if (!ball || !ball.position) return null;
    return worldRect(ball.position.x, ball.position.y, padMeters, GC().View.ballHeight(ballId));
}

/** Pitch position {x, y} at which a ball / the flag runner is drawn, or null. */
export function ballPosition(ballId) {
    const ball = gameReady() ? drawn('balls', ballId) : null;
    return (ball && ball.position) || null;
}

export function flagRunnerPosition() {
    if (!gameReady() || !GC().State.gameState.flag_runner_on_pitch) return null;
    const runner = drawn('flag_runner');
    return (runner && runner.position) || null;
}

export function findBall(predicate) {
    if (!gameReady()) return null;
    const balls = GC().State.gameState.balls || {};
    for (const id of Object.keys(balls)) {
        if (predicate(balls[id])) return balls[id];
    }
    return null;
}

export function hoopRect(hoopId, padMeters = 1.4) {
    if (!gameReady()) return null;
    const hoop = GC().State.gameState.hoops[hoopId];
    if (!hoop || !hoop.position) return null;
    const shape = GC().View.hoopShape(hoopId);
    if (shape) {
        // the whole hoop of the broadcast view, from its foot to the top of the ring
        const { x, y, radius, centerHeight } = shape;
        return rectAround([
            toViewport(x, y),
            toViewport(x, y - radius, centerHeight), toViewport(x, y + radius, centerHeight),
            toViewport(x, y, centerHeight - radius), toViewport(x, y, centerHeight + radius),
        ], Math.max(6, 0.2 * padMeters * GC().View.pxPerMeterAt(x, y)));
    }
    return worldRect(hoop.position.x, hoop.position.y, padMeters);
}

export function flagRunner() {
    if (!gameReady()) return null;
    return GC().State.gameState.flag_runner || null;
}

/** Null while the flag seeker phase is off — the flag runner is not on the pitch then. */
export function flagRunnerRect(padMeters = 1.2) {
    if (!gameReady() || !GC().State.gameState.flag_runner_on_pitch) return null;
    const runner = drawn('flag_runner');
    if (!runner || !runner.position) return null;
    return bodyRect(runner.position, padMeters);
}

export function findBalls(predicate) {
    if (!gameReady()) return [];
    const balls = GC().State.gameState.balls || {};
    return Object.keys(balls).map((id) => balls[id]).filter(predicate);
}

export function findHoops(predicate) {
    if (!gameReady()) return [];
    const hoops = GC().State.gameState.hoops || {};
    return Object.keys(hoops).map((id) => hoops[id]).filter(predicate);
}

/** The strip along the bottom of the pitch in which the bars of a charging throw appear (drawThrowChargeBars). */
export function throwBarRect() {
    if (!gameReady()) return null;
    const rect = GC().State.canvas.getBoundingClientRect();
    const height = 26;
    // inset, so the highlight around it stays on screen
    return { left: rect.left + 6, top: rect.top + rect.height - height - 4, width: rect.width - 12, height };
}

export function domRect(selector) {
    const el = document.querySelector(selector);
    if (!el) return null;
    const rect = el.getBoundingClientRect();
    return { left: rect.left, top: rect.top, width: rect.width, height: rect.height };
}

/** The icons of the tactics with the chip, and the place where the moves open beside their icon; empty where the trainee has no tactics. */
function tacticsRects() {
    const icon = domRect('#tacticButton');
    if (!icon || icon.width === 0) return [];
    const rects = [icon];
    for (const selector of ['#tacticChip', '#seekerTacticButton', '#seekerTacticChip']) {
        const rect = domRect(selector);
        if (rect && rect.width > 0) rects.push(rect);
    }
    const moves = domRect('#movesButton');
    if (moves && moves.width > 0) {
        const width = Math.min(440, 0.66 * window.innerWidth - 70);
        const height = 86; // two rows of moves
        rects.push(moves, { left: moves.left - 8 - width, top: moves.top + moves.height - height, width, height });
    }
    return rects;
}

/** Rects of all players, balls, the flag runner, the scorebug, the box of the startup, the camera and switch buttons and the tactics — for bubble placement avoidance. */
export function obstacleRects() {
    const rects = [];
    if (gameReady()) {
        const gs = GC().State.gameState;
        for (const id of Object.keys(gs.players || {})) {
            const rect = playerRect(id, 1.2);
            if (rect) rects.push(rect);
        }
        for (const id of Object.keys(gs.balls || {})) {
            const rect = ballRect(id, 0.6);
            if (rect) rects.push(rect);
        }
        const runnerRect = flagRunnerRect(1.2);
        if (runnerRect) rects.push(runnerRect);
    }
    const scorebug = domRect('.game-ui .scorebug');
    if (scorebug) rects.push(scorebug);
    for (const selector of ['#viewToggleButton', '#viewTurnButton', '#switchSamePositionButton', '#switchNextPositionButton', '#startupBox']) {
        const rect = domRect(selector);
        if (rect && rect.width > 0) rects.push(rect);
    }
    rects.push(...tacticsRects());
    return rects;
}
