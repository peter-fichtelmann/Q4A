// The events of a recording as texts, and as sounds and referee calls while it is played.

import { State } from '../js_game-client/state.js';
import * as Audio from '../js_game-client/audio.js';
import { flyingDodgeballTeam, isCaughtByOpponent } from '../js_game-client/palette.js';
import {
  handlePenaltyTurnover, handleReset, handleInbounding, handleDelayWarning, ruleLabel,
} from '../js_game-client/penalty_announcements.js';

const MAX_CHEER_SPEED = 2;

/** Game time as on the scoreboard, "12:05". */
export function clockText(gameSeconds) {
  const total = Math.floor(gameSeconds);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
}

function scoreText(event) {
  return `${event.score[0]} - ${event.score[1]}`;
}

/** What an event of the timeline is called on screen; null for one that is not shown there. */
export function eventText(event) {
  const team = State.teamNames[event.team];
  switch (event.type) {
    case 'goal': return I18N.t('Goal for {team}: {score}', { team, score: scoreText(event) });
    case 'catch': return I18N.t('Flag caught by {team}: {score}', { team, score: scoreText(event) });
    case 'flag_runner': return I18N.t('The flag runner enters the pitch');
    case 'seekers': return I18N.t('The seekers enter the pitch');
    case 'overtime': return I18N.t('Overtime up to {setScore} points', { setScore: event.set_score });
    case 'game_over': return I18N.t('Final score: {score}', { score: scoreText(event) });
    case 'penalty_turnover': return I18N.t(ruleLabel(event.rule));
    default: return null;
  }
}

/** Sound of an event that the replay has just run over forwards at `speed`. */
export function announceEvent(event, speed) {
  if ((event.type === 'goal' || event.type === 'catch') && speed <= MAX_CHEER_SPEED) Audio.playScoreSound();
  if (speed > 1) return; // the referee would talk behind the play
  if (event.type === 'penalty_turnover') handlePenaltyTurnover(event);
  else if (event.type === 'reset') handleReset(event);
  else if (event.type === 'delay_of_game_warning') handleDelayWarning(event);
  else if (event.type === 'inbounding') handleInbounding(event);
}

/** Swell the crowd when somebody was beaten, or caught an opponent dodgeball, between these two ticks. */
export function announceBeats(before, now, speed) {
  if (speed > MAX_CHEER_SPEED) return;
  for (const id in now.players) {
    if (now.players[id].is_knocked_out && !before.players[id].is_knocked_out) { Audio.swellAtmosphere(); return; }
  }
  for (const id in now.balls) {
    if (isCaughtByOpponent(flyingDodgeballTeam(before.balls[id]), now.balls[id])) { Audio.swellForCatch(); return; }
  }
}
