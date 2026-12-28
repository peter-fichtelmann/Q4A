// Colours and the small "what is this entity" helpers both renderers share.

/** Every colour the renderers need: window.CLIENT_COLORS (client_palette.js), else a default. */
export function getColors() {
  const palette = (typeof window !== 'undefined' && window.CLIENT_COLORS) ? window.CLIENT_COLORS : {};
  const roleColors = palette.roles || {};
  const teamColors = palette.teams || {};
  const ballColors = palette.balls || {};
  return {
    teamA: teamColors.a || '#c878ff',
    teamB: teamColors.b || '#ff9632',
    keeper: roleColors.keeper || '#7cfc00',
    chaser: roleColors.chaser || '#ffffff',
    beater: roleColors.beater || '#000000',
    seeker: roleColors.seeker || '#ffff00',
    volleyball: ballColors.volleyball || '#e6e6e6',
    dodgeball: ballColors.dodgeball || '#ff0064',
    flagRunner: palette.flagRunner || '#ffff00',
    selectedPlayer: palette.selectedPlayer || '#ffff00',
    immunityShield: palette.immunityShield || '#808080',
    claimLine: palette.claimLine || '#ff0000',
    positionAllowed: palette.positionAllowed || '#00e676',
    positionForbidden: palette.positionForbidden || '#ff1744',
  };
}

/** 'A' or 'B' for anything that carries a team in one of the formats the server uses. */
export function teamLetter(team) {
  return (team === 'A' || team === 0 || team === '0' || team === 'team_0') ? 'A' : 'B';
}

/** 'keeper' | 'chaser' | 'beater' | 'seeker' | '' */
export function roleName(player) {
  return String((player && player.role) || '').toLowerCase();
}

export function isDodgeball(ball) {
  return ball.ball_type === 'dodgeball' || ball.ball_type === 'DODGEBALL' || ball.ball_type === 'bludger';
}

export function isVolleyball(ball) {
  return ball.ball_type === 'volleyball' || ball.ball_type === 'VOLLEYBALL' || ball.ball_type === 'quaffle';
}

/** Team ('A' | 'B' | null) whose dodgeball flies free right now and can beat the others. */
export function flyingDodgeballTeam(ball) {
  if (!isDodgeball(ball) || isHeld(ball) || ball.is_in_turnover) return null;
  return ball.possession_team !== undefined && ball.possession_team !== null ? teamLetter(ball.possession_team) : null;
}

/** Whether a dodgeball that belonged to `flyingTeam` (flyingDodgeballTeam) a moment ago is now in the hands of an opponent, who caught it. */
export function isCaughtByOpponent(flyingTeam, ball) {
  return flyingTeam !== null && isHeld(ball) && ball.possession_team !== undefined && ball.possession_team !== null
    && teamLetter(ball.possession_team) !== flyingTeam;
}

/** True for both forms of holder_id: a player id (full state) or true (binary state). */
export function isHeld(ball) {
  return ball.holder_id !== undefined && ball.holder_id !== null && ball.holder_id !== false;
}

/**
 * Team ('A' | 'B' | null) a dodgeball belongs to right now: its holder's, else the
 * team in possession. Binary states flag a held ball with holder_id === true (no id).
 */
export function dodgeballTeam(ball, gs) {
  if (isHeld(ball) && ball.holder_id !== true && gs.players && gs.players[ball.holder_id]) {
    return teamLetter(gs.players[ball.holder_id].team);
  }
  if (ball.possession_team !== undefined && ball.possession_team !== null) return teamLetter(ball.possession_team);
  return null;
}
