// Anchor resolvers for the game page: convert world coordinates (meters) to
// viewport pixel rects using the same transform as the game renderer
// (GameClient.View: the top-down picture or the broadcast camera).
// All functions return null when the required state is unavailable.

function GC() {
    return window.GameClient || null;
}

export function gameReady() {
    const gc = GC();
    return Boolean(gc && gc.State && gc.State.gameState && gc.State.canvas);
}

// Middle of a standing player's body, in meters above the pitch. Only the broadcast
// camera sees height; in the top-down view a rect sits on the pitch position either way.
const BODY_CENTER_HEIGHT = 0.9;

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

/** Rect spanning a world-coordinate box (x0,y0)..(x1,y1). */
export function worldBoxRect(x0, y0, x1, y1) {
    if (!gameReady()) return null;
    // All four corners: seen through the broadcast camera the box is not a rectangle.
    const corners = [toViewport(x0, y0), toViewport(x1, y0), toViewport(x0, y1), toViewport(x1, y1)];
    const xs = corners.map((c) => c.x);
    const ys = corners.map((c) => c.y);
    const left = Math.min(...xs);
    const top = Math.min(...ys);
    return { left, top, width: Math.max(...xs) - left, height: Math.max(...ys) - top };
}

export function config() {
    return gameReady() ? GC().Config : null;
}

export function state() {
    return gameReady() ? GC().State : null;
}

/** The view module: which picture is on screen (top-down or broadcast) and how to switch it. */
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

export function playerRect(playerId, padMeters = 1.0) {
    const player = getPlayer(playerId);
    if (!player || !player.position) return null;
    return worldRect(player.position.x, player.position.y, padMeters, BODY_CENTER_HEIGHT);
}

export function getBall(ballId) {
    if (!gameReady()) return null;
    return GC().State.gameState.balls[ballId] || null;
}

export function ballRect(ballId, padMeters = 0.8) {
    const ball = getBall(ballId);
    if (!ball || !ball.position) return null;
    return worldRect(ball.position.x, ball.position.y, padMeters, GC().View.ballHeight(ballId));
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
    return worldRect(hoop.position.x, hoop.position.y, padMeters);
}

export function flagRunner() {
    if (!gameReady()) return null;
    return GC().State.gameState.flag_runner || null;
}

/** Null while the flag seeker phase is off — the flag runner is not on the pitch then. */
export function flagRunnerRect(padMeters = 1.2) {
    if (!gameReady() || !GC().State.gameState.flag_runner_on_pitch) return null;
    const runner = flagRunner();
    if (!runner || !runner.position) return null;
    return worldRect(runner.position.x, runner.position.y, padMeters, BODY_CENTER_HEIGHT);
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

export function domRect(selector) {
    const el = document.querySelector(selector);
    if (!el) return null;
    const rect = el.getBoundingClientRect();
    return { left: rect.left, top: rect.top, width: rect.width, height: rect.height };
}

/** Rects of all players, balls, and the scorebug — for bubble placement avoidance. */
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
    return rects;
}
