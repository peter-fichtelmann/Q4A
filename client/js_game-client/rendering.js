// Draws every frame on the 2D canvas: the whole top-down picture of the pitch, and the HUD
// that lies over the pitch in every view. The 3D picture itself is drawn by broadcast/.

import { Config } from './config.js';
import { State } from './state.js';
import { updateViewport } from './viewport.js';
import { updateMatchPopups, teamScoreText } from './match_popups.js';
import { updateStartupBox, isChoosingPosition } from './startup.js';
import { drawPenaltyAnnouncements } from './penalty_announcements.js';
import { drawDefenceCall } from './tactics.js';
import { buildRenderableState } from './render_state.js';
import { getColors, teamLetter, roleName, isHeld, isDodgeball, isVolleyball, dodgeballTeam } from './palette.js';
import { followedPlayerId } from './followed_player.js';
import * as View from './view.js';

// Full pulse sweep (faint -> clear -> faint) of the dodgeball immunity shield, in ms.
const IMMUNITY_SHIELD_CYCLE_MS = 2000;
const IMMUNITY_SHIELD_MIN_ALPHA = 0.3;
const IMMUNITY_SHIELD_MAX_ALPHA = 0.9;

function immunityShieldAlpha() {
  const nowMs = (typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now();
  const phase = (nowMs % IMMUNITY_SHIELD_CYCLE_MS) / IMMUNITY_SHIELD_CYCLE_MS;
  // Triangle wave: linear up over the first half of the cycle, linear down over the second.
  const ramp = phase < 0.5 ? phase * 2 : 2 - phase * 2;
  return IMMUNITY_SHIELD_MIN_ALPHA + (IMMUNITY_SHIELD_MAX_ALPHA - IMMUNITY_SHIELD_MIN_ALPHA) * ramp;
}

// Grey shield badge drawn over an immune player, inscribed in the player circle.
function drawImmunityShield(ctx, cx, cy, radiusPx, color) {
  const halfW = radiusPx * 0.85;
  const halfH = radiusPx;
  ctx.save();
  ctx.globalAlpha = immunityShieldAlpha();
  ctx.translate(cx, cy);
  ctx.beginPath();
  ctx.moveTo(-halfW, -halfH);
  ctx.lineTo(halfW, -halfH);
  ctx.lineTo(halfW, halfH * 0.15);
  ctx.quadraticCurveTo(halfW, halfH * 0.7, 0, halfH);
  ctx.quadraticCurveTo(-halfW, halfH * 0.7, -halfW, halfH * 0.15);
  ctx.closePath();
  ctx.fillStyle = color;
  ctx.fill();
  ctx.lineWidth = Math.max(1, radiusPx * 0.12);
  ctx.strokeStyle = '#3c3c3c';
  ctx.stroke();
  ctx.restore();
}

const CLAIM_LINE_ALPHA = 0.25;

function isBeaterRole(role) {
  return role === 'beater' || role === 'BEATER';
}

// Number counted down above the stalled volleyball (see VolleyballLogic._check_stalled_volleyball).
function drawStalledCountdown(ctx, bx, by, seconds, xScale) {
  const fontPx = Math.max(12, xScale * 1.1);
  const cy = by - Math.max(10, Config.VOLLEYBALL_RADIUS * xScale * 4) - fontPx * 0.5;
  ctx.save();
  ctx.font = `bold ${fontPx}px sans-serif`;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.lineWidth = Math.max(2, fontPx * 0.15);
  ctx.strokeStyle = 'rgba(0, 0, 0, 0.75)';
  ctx.fillStyle = '#ffffff';
  ctx.strokeText(String(seconds), bx, cy);
  ctx.fillText(String(seconds), bx, cy);
  ctx.restore();
}

// Glowing red line from a claiming beater to the third dodgeball they claimed.
// Only beaters see it: it tells them which ball is taken and who has the free way.
function drawClaimLine(ctx, gs, worldToScreen, xScale, color) {
  if (!gs.players || !gs.balls || !gs.third_dodgeball_id) return;
  const me = gs.players[State.localPlayerId];
  if (!me || !isBeaterRole(me.role)) return;
  const ball = gs.balls[gs.third_dodgeball_id];
  if (!ball) return;
  const bpos = ball.position || ball.pos || ball;
  const lineWidth = Math.max(1, 0.25 * Config.PLAYER_RADIUS * xScale);
  for (const player of Object.values(gs.players)) {
    if (!player.is_claiming) continue;
    const ppos = player.position || player.pos || player;
    const from = worldToScreen(ppos.x, ppos.y); const to = worldToScreen(bpos.x, bpos.y);
    ctx.save();
    ctx.globalAlpha = CLAIM_LINE_ALPHA;
    ctx.strokeStyle = color; ctx.lineWidth = lineWidth; ctx.lineCap = 'round';
    ctx.shadowColor = color; ctx.shadowBlur = lineWidth * 1.5;
    ctx.beginPath(); ctx.moveTo(from.x, from.y); ctx.lineTo(to.x, to.y); ctx.stroke();
    ctx.restore();
  }
}

// Before the game: the volleyball runner starting line, where the steered player may start (green)
// or not (red) along the starting sideline, and a ring in the same colours around everybody choosing.
function drawStartupMarks(ctx, gs, worldToScreen, xScale, colors) {
  const { startup } = State;
  if (!startup) return;
  ctx.save();
  const { y, half_length: halfLength } = startup.runner_line;
  const lineStart = worldToScreen(Config.PITCH_LENGTH / 2 - halfLength, y); const lineEnd = worldToScreen(Config.PITCH_LENGTH / 2 + halfLength, y);
  ctx.strokeStyle = '#000000'; ctx.lineWidth = Math.max(1, xScale / 15);
  ctx.beginPath(); ctx.moveTo(lineStart.x, lineStart.y); ctx.lineTo(lineEnd.x, lineEnd.y); ctx.stroke();

  if (isChoosingPosition()) {
    const radius = Config.PLAYER_RADIUS;
    const strip = (fromX, toX, color) => {
      const from = worldToScreen(fromX, 0); const to = worldToScreen(toX, 2 * radius);
      ctx.fillStyle = color; ctx.fillRect(from.x, from.y, to.x - from.x, to.y - from.y);
    };
    ctx.globalAlpha = 0.45;
    strip(0, Config.PITCH_LENGTH, colors.positionForbidden);
    ctx.globalAlpha = 0.9;
    // the ranges are for the player's centre: widened, so that the whole player fits on the green
    for (const [low, high] of startup.zones[gs.players[State.localPlayerId].team] || []) strip(low - radius, high + radius, colors.positionAllowed);
  }
  ctx.globalAlpha = 1;
  ctx.lineWidth = 0.4 * Config.PLAYER_RADIUS * xScale;
  for (const [id, allowed] of Object.entries(startup.choosing)) {
    const player = gs.players[id];
    if (!player) continue;
    const at = worldToScreen(player.position.x, player.position.y);
    ctx.strokeStyle = allowed ? colors.positionAllowed : colors.positionForbidden;
    ctx.beginPath(); ctx.arc(at.x, at.y, 1.55 * Config.PLAYER_RADIUS * xScale, 0, Math.PI * 2); ctx.stroke();
  }
  ctx.restore();
}

// Light blue bars along the bottom of the screen, filled from left to right with each tick the steered
// player charges a throw; all filled = full strength. After the throw they stay for THROW_BARS_HOLD_MS
// and then fade out over THROW_BARS_FADE_MS.
const THROW_BARS_HOLD_MS = 500;
const THROW_BARS_FADE_MS = 500;

function drawThrowChargeBars(ctx) {
  const { fullTicks, endedTicks, endedAt } = State.throwCharge;
  let ticks = State.throwCharge.ticks;
  let alpha = 1;
  if (!ticks && endedAt !== null) {
    const elapsed = performance.now() - endedAt;
    if (elapsed < THROW_BARS_HOLD_MS + THROW_BARS_FADE_MS) {
      ticks = endedTicks;
      alpha = Math.min(1, 1 - (elapsed - THROW_BARS_HOLD_MS) / THROW_BARS_FADE_MS);
    }
  }
  if (!ticks || !fullTicks) return;
  const margin = 8, gap = 4, height = 10;
  const width = (Config.CANVAS_WIDTH - 2 * margin - (fullTicks - 1) * gap) / fullTicks;
  const y = Config.CANVAS_HEIGHT - margin - height;
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.lineWidth = 1;
  ctx.strokeStyle = 'rgba(173, 216, 255, 0.9)';
  for (let i = 0; i < fullTicks; i++) {
    const x = margin + i * (width + gap);
    ctx.fillStyle = i < ticks ? 'rgba(135, 206, 250, 0.95)' : 'rgba(135, 206, 250, 0.15)';
    ctx.fillRect(x, y, width, height);
    ctx.strokeRect(x + 0.5, y + 0.5, width - 1, height - 1);
  }
  ctx.restore();
}

// Arrows at the screen edge toward balls that are outside the picture.
function drawOffScreenBallIndicators(ctx, offScreenBalls, scale) {
  const triangleSize = Math.max(3, 0.35 * scale);
  const edgeMargin = Math.max(5, 0.5 * scale);
  const halfWidth = Config.CANVAS_WIDTH / 2;
  const halfHeight = Config.CANVAS_HEIGHT / 2;
  ctx.save();
  for (const ballInfo of offScreenBalls) {
    const dirX = ballInfo.screen.x - halfWidth;
    const dirY = ballInfo.screen.y - halfHeight;
    if (dirX === 0 && dirY === 0) continue;
    const distance = Math.sqrt(dirX * dirX + dirY * dirY);
    const normalizedX = dirX / distance;
    const normalizedY = dirY / distance;
    let edgeX, edgeY;
    const timeToVerticalEdge = normalizedX > 0 ? (halfWidth - edgeMargin) / normalizedX : (-halfWidth + edgeMargin) / normalizedX;
    const timeToHorizontalEdge = normalizedY > 0 ? (halfHeight - edgeMargin) / normalizedY : (-halfHeight + edgeMargin) / normalizedY;
    const time = Math.min(Math.abs(timeToVerticalEdge), Math.abs(timeToHorizontalEdge));
    edgeX = halfWidth + normalizedX * time;
    edgeY = halfHeight + normalizedY * time;
    edgeX = Math.max(edgeMargin, Math.min(Config.CANVAS_WIDTH - edgeMargin, edgeX));
    edgeY = Math.max(edgeMargin, Math.min(Config.CANVAS_HEIGHT - edgeMargin, edgeY));
    const angle = Math.atan2(dirY, dirX);
    ctx.fillStyle = ballInfo.color; ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 1; ctx.globalAlpha = ballInfo.isDead ? 0.3 : 0.8;
    ctx.save(); ctx.translate(edgeX, edgeY); ctx.rotate(angle);
    ctx.beginPath(); ctx.moveTo(triangleSize, 0); ctx.lineTo(-triangleSize / 2, -triangleSize / 2); ctx.lineTo(-triangleSize / 2, triangleSize / 2); ctx.closePath();
    ctx.fill(); ctx.stroke(); ctx.restore();
  }
  ctx.restore();
}

// Delay-of-game clock next to the volleyball: an arrow in the direction the team in possession
// has to advance, through a clock face that fills up with the delay bin.
// `forward`: direction of team_0's attack (+x on the pitch) on screen, a unit vector.
function drawDelayClock(ctx, bx, by, delayBin, possessionCode, scale, lineThickness, forward) {
  const indicatorRadius = Math.max(3, Config.VOLLEYBALL_RADIUS * scale * 5);
  const baseOffsetX = Math.max(6, Config.VOLLEYBALL_RADIUS * scale * 10);
  // positive offset if team_0 (possession_code=1), negative if team_1 (possession_code=2)
  const offsetDirection = (possessionCode === 1) ? 1 : -1;
  const offsetX = offsetDirection * baseOffsetX;
  // draw arrow from volleyball through clock indicator center
  try {
    // line from ball to clock edge
    const dx1 = offsetX - offsetDirection * indicatorRadius;
    ctx.save();
    ctx.globalAlpha = 0.6;
    ctx.strokeStyle = '#ffffff';
    ctx.lineWidth = Math.max(1, 2 * lineThickness);
    // drawn along the x axis from the ball, turned to where forward points on screen
    ctx.translate(bx, by);
    ctx.rotate(Math.atan2(forward.y, forward.x));
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.lineTo(dx1, 0);
    ctx.stroke();
    // line from clock edge to arrow head
    const dx2 = 2 * offsetX; const dy2 = 0;
    const startX2 = offsetX + offsetDirection * indicatorRadius;
    const endX2 = dx2;
    const angle = Math.atan2(dy2, dx2);
    const arrowHead = Math.max(3, 0.8 * indicatorRadius);
    ctx.beginPath();
    ctx.moveTo(startX2, 0);
    ctx.lineTo(endX2, 0);
    ctx.stroke();
    // arrow head
    ctx.translate(endX2 + offsetDirection * arrowHead, 0);
    ctx.rotate(angle);
    ctx.fillStyle = '#ffffff';
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.lineTo(-arrowHead, arrowHead * 0.5);
    ctx.lineTo(-arrowHead, -arrowHead * 0.5);
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  } catch (e) { console.log('Error drawing delay-of-game arrow:', e); }
  const endAngle = (Math.PI * 2) * (Math.min(7, delayBin) / 8);
  const startAngle = -Math.PI / 2;
  const fillAngle = startAngle + endAngle;
  const cx = bx + offsetX * forward.x;
  const cy = by + offsetX * forward.y;
  // draw faint circle outline of the clock
  ctx.save();
  ctx.globalAlpha = 0.6;
  ctx.strokeStyle = '#ffffff';
  ctx.lineWidth = Math.max(1, indicatorRadius * 0.1);
  ctx.beginPath();
  ctx.arc(cx, cy, indicatorRadius, 0, Math.PI * 2);
  ctx.stroke();
  ctx.restore();

  // draw filled wedge corresponding to the delay bin in the clock
  ctx.save();
  ctx.globalAlpha = 0.7;
  ctx.fillStyle = '#808080';
  ctx.beginPath();
  ctx.moveTo(cx, cy);
  ctx.arc(cx, cy, indicatorRadius, startAngle, fillAngle, false);
  ctx.closePath();
  ctx.fill();
  ctx.restore();

  // draw clock quarter marks
  for (let i = 0; i < 8; i++) {
    const angle = startAngle + (i * Math.PI / 4);
    const innerRadius = indicatorRadius * 0.75;
    const outerRadius = indicatorRadius;
    const x1 = cx + innerRadius * Math.cos(angle);
    const y1 = cy + innerRadius * Math.sin(angle);
    const x2 = cx + outerRadius * Math.cos(angle);
    const y2 = cy + outerRadius * Math.sin(angle);
    ctx.save();
    ctx.globalAlpha = 0.6;
    ctx.strokeStyle = '#ffffff';
    ctx.lineWidth = Math.max(1, indicatorRadius * 0.1);
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.stroke();
    ctx.restore();
  }
}

/** The pitch from above: lines, hoops, players and balls as flat shapes. The top-down view only. */
function drawTopDownWorld(ctx, gs) {
  const { xScale, yScale, offsetX, offsetY } = View.topDownTransform();

  function worldToScreen(x, y) { return { x: x * xScale + offsetX, y: y * yScale + offsetY }; }
  function isVisible(x, y, m = 2) {
    if (!State.viewport.enabled) return true;
    const s = worldToScreen(x, y);
    return s.x >= -m && s.x <= Config.CANVAS_WIDTH + m && s.y >= -m && s.y <= Config.CANVAS_HEIGHT + m;
  }

  ctx.fillStyle = '#146e0aff'; ctx.fillRect(0, 0, Config.CANVAS_WIDTH, Config.CANVAS_HEIGHT);

  const lineThickness = Math.max(1, xScale / 15); ctx.lineWidth = lineThickness; ctx.strokeStyle = '#000000';

  let centerX, keeperAX, keeperBX;
  const centerScreen = worldToScreen(Config.PITCH_LENGTH / 2, 0);
  const keeperAScreen = worldToScreen(Config.KEEPER_ZONE_X, 0);
  const keeperBScreen = worldToScreen(Config.PITCH_LENGTH - Config.KEEPER_ZONE_X, 0);
  centerX = centerScreen.x; keeperAX = keeperAScreen.x; keeperBX = keeperBScreen.x;
  if (centerX >= 0 && centerX <= Config.CANVAS_WIDTH) { ctx.beginPath(); ctx.moveTo(centerX, 0); ctx.lineTo(centerX, Config.CANVAS_HEIGHT); ctx.stroke(); }
  if (keeperAX >= 0 && keeperAX <= Config.CANVAS_WIDTH) { ctx.beginPath(); ctx.moveTo(keeperAX, 0); ctx.lineTo(keeperAX, Config.CANVAS_HEIGHT); ctx.stroke(); }
  if (keeperBX >= 0 && keeperBX <= Config.CANVAS_WIDTH) { ctx.beginPath(); ctx.moveTo(keeperBX, 0); ctx.lineTo(keeperBX, Config.CANVAS_HEIGHT); ctx.stroke(); }

  ctx.strokeStyle = '#641111ff'; ctx.lineWidth = 4 * lineThickness;
  if (State.viewport.enabled) {
    const topLeft = worldToScreen(0, 0); const bottomRight = worldToScreen(Config.PITCH_LENGTH, Config.PITCH_WIDTH);
    ctx.beginPath(); ctx.rect(topLeft.x, topLeft.y, bottomRight.x - topLeft.x, bottomRight.y - topLeft.y); ctx.stroke();
  } else { ctx.beginPath(); ctx.rect(0, 0, Config.CANVAS_WIDTH, Config.CANVAS_HEIGHT); ctx.stroke(); }

  const colors = getColors();
  const knocked_out_alpha = 0.5; const is_dead_alpha = 0.5;

  if (gs.hoops) {
    const colour_hoop_A = '#000000'; const colour_hoop_B = '#000000';
    for (const hoop of Object.values(gs.hoops)) {
      const hp = hoop.position || hoop.pos || hoop;
      if (!isVisible(hp.x, hp.y)) continue;
      const hs = worldToScreen(hp.x, hp.y); const hx = hs.x, hy = hs.y;
      const hoopRadiusM = (hoop.radius !== undefined) ? hoop.radius : (Config.HOOP_RADIUS / 2);
      const halfWidthPx = 0.5 * 0.3 * xScale; const halfLengthPx = hoopRadiusM * xScale;
      ctx.strokeStyle = (hoop.team === 'A' || hoop.team === 0) ? colour_hoop_A : colour_hoop_B;
      ctx.lineWidth = lineThickness;
      ctx.beginPath(); ctx.ellipse(hx, hy, halfWidthPx, halfLengthPx, 0, 0, Math.PI * 2); ctx.stroke();
    }
  }

  if (gs.flag_runner && gs.flag_runner_on_pitch) {
    const frPos = gs.flag_runner.position || gs.flag_runner.pos;
    if (frPos && isVisible(frPos.x, frPos.y)) {
      const frs = worldToScreen(frPos.x, frPos.y);
      const frRadius = (gs.flag_runner.radius !== undefined) ? gs.flag_runner.radius : Config.FLAG_RUNNER_RADIUS;
      ctx.save(); ctx.fillStyle = colors.flagRunner;
      ctx.beginPath(); ctx.arc(frs.x, frs.y, Math.max(2, frRadius * xScale), 0, Math.PI * 2); ctx.fill(); ctx.restore();
    }
  }

  // Under players and balls, so it reads as a lane on the pitch.
  drawClaimLine(ctx, gs, worldToScreen, xScale, colors.claimLine);
  drawStartupMarks(ctx, gs, worldToScreen, xScale, colors);

  if (gs.players) {
    for (const player of Object.values(gs.players)) {
      const role = roleName(player);
      if (role === 'seeker' && !gs.seeker_on_pitch) continue;
      const pos = player.position || player.pos || player;
      const margin = (player.id === State.localPlayerId) ? 10 : 2;
      if (!isVisible(pos.x, pos.y, margin)) continue;
      const ps = worldToScreen(pos.x, pos.y); const px = ps.x, py = ps.y;
      // knocked out, or choosing a starting position: no contact with others
      const isGhost = player.is_knocked_out || Boolean(State.startup && player.id in State.startup.choosing);
      const colour = teamLetter(player.team) === 'A' ? colors.teamA : colors.teamB; let sizePx = Config.PLAYER_RADIUS * xScale;
      ctx.fillStyle = colour; ctx.save(); if (isGhost) ctx.globalAlpha = knocked_out_alpha; else ctx.globalAlpha = 1.0;
      ctx.beginPath(); ctx.arc(px, py, Math.max(2, sizePx), 0, Math.PI * 2); ctx.fill(); ctx.restore();

      const headbandW = 0.4 * Config.PLAYER_RADIUS * xScale; const headbandH = 1.25 * Config.PLAYER_RADIUS * yScale;
      const vel = player.velocity || player.vel || player.v || { x: 0, y: -1 };
      const velMag = Math.hypot(vel.x * xScale || 0, vel.y * yScale || 0);
      const angle = velMag > 1e-3 ? Math.atan2(vel.y * yScale, vel.x * xScale) : 0;
      ctx.save(); ctx.translate(px, py); ctx.rotate(angle);
      ctx.fillStyle = colors[role] || colors.chaser; if (isGhost) ctx.globalAlpha = knocked_out_alpha; else ctx.globalAlpha = 1.0;
      ctx.fillRect(-0.01 * headbandW, -0.5 * headbandH, Math.max(0.5, headbandW), Math.max(1, headbandH)); ctx.restore();

      if (player.dodgeball_immunity) drawImmunityShield(ctx, px, py, Math.max(2, sizePx) * 0.8, colors.immunityShield);

      if (player.id === State.localPlayerId) {
        const lw = 0.15 * Config.PLAYER_RADIUS * xScale; ctx.save(); ctx.strokeStyle = colors.selectedPlayer; ctx.lineWidth = lw;
        ctx.beginPath(); ctx.arc(px, py, Math.max(2, sizePx + lw), 0, Math.PI * 2); ctx.stroke(); ctx.restore();
        if (player.has_ball && player.direction) {
          const dirX = player.direction.x; const dirY = player.direction.y; const dm = Math.sqrt(dirX * dirX + dirY * dirY);
          if (dm > 0.001) {
            const ndx = dirX / dm; const ndy = dirY / dm; const maxD = Math.max(Config.CANVAS_WIDTH, Config.CANVAS_HEIGHT);
            let ballX = px, ballY = py;
            if (gs.balls) {
              // Binary states flag a held ball with holder_id === true (no id), so take the nearest held ball.
              const pw = player.position || player.pos || player;
              let bestD = Infinity;
              for (const ball of Object.values(gs.balls)) {
                if (ball.holder_id !== player.id && ball.holder_id !== true) continue;
                const bp = ball.position || ball.pos || ball;
                const d = Math.hypot(bp.x - pw.x, bp.y - pw.y);
                if (d < bestD) { bestD = d; const bs = worldToScreen(bp.x, bp.y); ballX = bs.x; ballY = bs.y; }
              }
            }
            const startX = ballX, startY = ballY; const endX = ballX + maxD * ndx; const endY = ballY + maxD * ndy;
            ctx.save(); ctx.strokeStyle = '#ffffff'; ctx.globalAlpha = 0.3; ctx.lineWidth = lineThickness; ctx.setLineDash([lineThickness * 4, lineThickness * 4]);
            ctx.beginPath(); ctx.moveTo(startX, startY); ctx.lineTo(endX, endY); ctx.stroke(); ctx.restore();
          }
        }
      }
    }
  }

  if (gs.balls) {
    for (const ball of Object.values(gs.balls)) {
      const bpos = ball.position || ball.pos || ball;
      if (!isVisible(bpos.x, bpos.y)) continue;
      const bs = worldToScreen(bpos.x, bpos.y); const bx = bs.x, by = bs.y;
      let color = colors.volleyball; let sizePx = xScale * 0.3;
      if (isDodgeball(ball)) { color = colors.dodgeball; sizePx = Config.DODGEBALL_RADIUS * xScale; }
      else if (isVolleyball(ball)) { color = colors.volleyball; sizePx = Config.VOLLEYBALL_RADIUS * xScale; }
      ctx.fillStyle = color; ctx.save(); if (ball.is_dead) { ctx.globalAlpha = is_dead_alpha; } else { ctx.globalAlpha = 1.0; }
      ctx.beginPath(); ctx.arc(bx, by, Math.max(1, sizePx), 0, Math.PI * 2); ctx.fill(); ctx.restore();

      // A dodgeball carries an edge in the colour of the team it belongs to right now.
      let possessionEdgeColor = null;
      if (isDodgeball(ball)) {
        const team = dodgeballTeam(ball, gs);
        if (team) possessionEdgeColor = (team === 'A') ? colors.teamA : colors.teamB;
        if (State.debug && State.debug.enabled) {
          console.log('Dodgeball edge:', { holder_id: ball.holder_id, possession_team: ball.possession_team, edgeColor: possessionEdgeColor });
        }
      }
      if (possessionEdgeColor) {
        const edgeWidth = Math.max(1, sizePx * 0.5);
        ctx.save(); ctx.strokeStyle = possessionEdgeColor; ctx.lineWidth = edgeWidth;
        if (ball.is_dead) { ctx.globalAlpha = is_dead_alpha; } else { ctx.globalAlpha = 1.0; }
        ctx.beginPath(); ctx.arc(bx, by, Math.max(1 + edgeWidth, sizePx + edgeWidth), 0, Math.PI * 2); ctx.stroke(); ctx.restore();
      }
    }
  }
}

/** Whether the player whose eyes we look through has this ball in their hands. */
function isHeldByFollowed(ball, gs) {
  const player = gs.players[followedPlayerId()];
  if (!isHeld(ball) || !player || !player.has_ball) return false;
  return Math.hypot(ball.position.x - player.position.x, ball.position.y - player.position.y) < 1;
}

/** Player view: whose eyes these are, and that they are knocked out, which cannot be seen from inside. */
function drawFollowedPlayer(ctx, gs) {
  const player = gs.players && gs.players[followedPlayerId()];
  if (!player) return;
  const team = teamLetter(player.team) === 'A' ? 0 : 1;
  const parts = [State.teamNames[team], I18N.t(roleName(player))];
  if (State.showNames && State.humanNames[player.id]) parts.unshift(I18N.playerName(State.humanNames[player.id]));
  if (player.is_knocked_out) parts.push(I18N.t('knocked out, back to hoops'));
  else if (player.dodgeball_immunity) parts.push(I18N.t('immune'));
  ctx.save();
  ctx.font = `bold ${Math.max(12, Math.round(Config.CANVAS_HEIGHT / 50))}px sans-serif`;
  ctx.textAlign = 'center'; ctx.textBaseline = 'bottom';
  ctx.fillStyle = '#ffffff';
  ctx.shadowColor = 'rgba(0,0,0,0.9)'; ctx.shadowBlur = 4;
  ctx.fillText(parts.join(' · '), Config.CANVAS_WIDTH / 2, Config.CANVAS_HEIGHT - 26);
  ctx.restore();
}

/** Writing a text lays out the page again, so only when it is a new one. */
function setText(elementId, text) {
  const element = document.getElementById(elementId);
  if (element.textContent !== text) element.textContent = text;
}

/**
 * Everything drawn over the picture of the pitch, in every view: names, the volleyball's
 * delay clock and stalled countdown, referee calls, the defence call of the keeper, arrows to off-screen balls, the throw
 * charge bars and the touch joystick. Also keeps the score bug and match popups up to date.
 */
function drawHud(ctx, gs) {
  const colors = getColors();
  const in3d = View.is3d();
  const playerView = State.view.mode === 'player';
  const scale = View.refScale();
  const lineThickness = Math.max(1, scale / 15);
  // The top-down view without the follow viewport shows the whole pitch: nothing is off screen there.
  const wholePitchVisible = !in3d && !State.viewport.enabled;
  const onScreen = (s, m = 2) => wholePitchVisible
    || (s.x >= -m && s.x <= Config.CANVAS_WIDTH + m && s.y >= -m && s.y <= Config.CANVAS_HEIGHT + m);

  if (gs.players && State.showNames && !State.isTutorial) {
    for (const player of Object.values(gs.players)) {
      const humanName = State.humanNames[player.id];
      if (!humanName) continue;
      if (roleName(player) === 'seeker' && !gs.seeker_on_pitch) continue;
      const pos = player.position || player.pos || player;
      const local = View.pxPerMeterAt(pos.x, pos.y);
      // Above the circle in the top-down view, above the head in the 3D views.
      const anchor = View.worldToScreen(pos.x, pos.y, View.nameHeight(player));
      if (!onScreen(anchor, (player.id === State.localPlayerId) ? 10 : 2)) continue;
      const bottom = in3d ? anchor.y - 3 : anchor.y - Math.max(2, Config.PLAYER_RADIUS * local) - 3;
      ctx.save(); ctx.globalAlpha = player.is_knocked_out ? 0.3 : 0.55; ctx.fillStyle = '#cccccc';
      ctx.font = `${Math.max(9, Math.round(0.75 * Config.PLAYER_RADIUS * local))}px sans-serif`;
      ctx.textAlign = 'center'; ctx.textBaseline = 'bottom';
      if (in3d) { ctx.globalAlpha = player.is_knocked_out ? 0.45 : 0.9; ctx.fillStyle = '#ffffff'; ctx.shadowColor = 'rgba(0,0,0,0.8)'; ctx.shadowBlur = 3; }
      ctx.fillText(I18N.playerName(humanName), anchor.x, bottom); ctx.restore();
    }
  }

  const offScreenBalls = [];
  if (gs.balls) {
    const delayBin = gs.delay_bin !== undefined ? gs.delay_bin : 0;
    const possessionCode = gs.possession_code !== undefined ? gs.possession_code : 0;
    const stalledCountdown = gs.stalled_countdown || 0;
    for (const ball of Object.values(gs.balls)) {
      const bpos = ball.position || ball.pos || ball;
      const ground = View.worldToScreen(bpos.x, bpos.y);
      // A player sees a ball near them in the air, not the grass under it.
      if (!onScreen(playerView ? View.worldToScreen(bpos.x, bpos.y, View.ballHeight(ball.id)) : ground)) {
        if (playerView && isHeldByFollowed(ball, gs)) continue;
        if (!wholePitchVisible) offScreenBalls.push({ screen: ground, color: isDodgeball(ball) ? colors.dodgeball : colors.volleyball, isDead: ball.is_dead });
        continue;
      }
      if (!isVolleyball(ball)) continue;
      // beside and above the ball where it is drawn, which in the 3D views is up in the air
      const anchor = in3d ? View.worldToScreen(bpos.x, bpos.y, View.ballHeight(ball.id)) : ground;
      const local = View.pxPerMeterAt(bpos.x, bpos.y);
      // render delay-of-game indicator near volleyball when bin > 0
      if (delayBin > 0) {
        const ahead = View.worldToScreen(bpos.x + 1, bpos.y);
        const length = Math.hypot(ahead.x - ground.x, ahead.y - ground.y) || 1;
        const forward = { x: (ahead.x - ground.x) / length, y: (ahead.y - ground.y) / length };
        drawDelayClock(ctx, anchor.x, anchor.y, delayBin, possessionCode, local, lineThickness, forward);
      }
      // stalled volleyball: count down the last seconds above the ball of a tackled carrier
      if (stalledCountdown > 0) drawStalledCountdown(ctx, anchor.x, anchor.y, stalledCountdown, local);
    }
  }

  // rule of a recent penalty turnover, at the spot where it happened
  drawPenaltyAnnouncements(ctx, (x, y) => View.worldToScreen(x, y), scale);
  drawDefenceCall(ctx, gs);

  // The catching team's score keeps a star after it, here and in the popups.
  if (gs.score) { setText('score0', teamScoreText(gs, 0)); setText('score1', teamScoreText(gs, 1)); }
  if (!State.playback) updateMatchPopups(gs);
  updateStartupBox();
  View.followStartup();
  if (gs.game_time !== undefined) {
    const total = Math.floor(gs.game_time); const m = Math.floor(total / 60); const s = total % 60; setText('gameTime', `${m}:${s.toString().padStart(2, '0')}`);
  }

  // The follow viewport keeps a spectator's picture still, so it points at no balls for them;
  // the 3D cameras move for everybody.
  const showArrows = in3d || (State.viewport.enabled && State.gameState && State.localPlayerId);
  if (showArrows && offScreenBalls.length > 0) drawOffScreenBallIndicators(ctx, offScreenBalls, scale);
  if (playerView) drawFollowedPlayer(ctx, gs);
  drawThrowChargeBars(ctx);

  if (State.isTouchDevice && (State.joystick.active || State.joystick.opacity > 0)) {
    ctx.save(); ctx.globalAlpha = State.joystick.opacity;
    ctx.strokeStyle = '#ffffff'; ctx.fillStyle = 'rgba(255,255,255,0.1)'; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.arc(State.joystick.centerX, State.joystick.centerY, State.joystick.baseRadius, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    ctx.fillStyle = 'rgba(255,255,255,0.8)'; ctx.beginPath(); ctx.arc(State.joystick.currentX, State.joystick.currentY, State.joystick.knobRadius, 0, Math.PI * 2); ctx.fill();
    ctx.restore();
  }
}

/** Draw one frame; `nowMs` is the frame's time (requestAnimationFrame), evener than the clock. */
export function renderGame(nowMs = performance.now()) {
  const in3d = View.is3d();
  const ctx = State.ctx; const gs = buildRenderableState({ predict: !in3d });
  if (!ctx) { console.log('No canvas context available'); return; }
  if (!gs) { if (State.debug.enabled) console.log('No game state available'); return; }

  if (in3d) {
    // The pitch is drawn in 3D on the canvas underneath; this one only carries the HUD.
    ctx.clearRect(0, 0, Config.CANVAS_WIDTH, Config.CANVAS_HEIGHT);
    View.renderBroadcast(gs, nowMs);
  } else {
    updateViewport(gs);
    drawTopDownWorld(ctx, gs);
  }
  State.renderState = gs;
  drawHud(ctx, gs);
}
