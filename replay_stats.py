"""
The match statistics of a logged game, for its replay (game_replay.py).

A room log has the state of every tick but not the calls that MatchStats gets from the game logic of a
running game. ReplayStats finds these events in the differences between two ticks and counts them with
the same MatchStats, so it also works for games that were logged before the replay had statistics.
"""
import math
from collections import defaultdict
from typing import Collection, Dict, Iterable, List, NamedTuple, Optional

from config import Config
from core.entities import Player, PlayerRole
from core.game_state import GameState
from core.match_stats import MatchStats
from state_broadcast import tick_time_seconds

MAX_BEAT_DISTANCE = 1.5  # m between a knocked out player and the dodgeball at the end of the tick
SLOT_TEAMS = {'a': 0, 'b': 1}


class _BallFacts(NamedTuple):
    holder_id: Optional[str]
    possession_team: Optional[int]
    is_in_turnover: bool
    is_unplayable: bool  # dead or being inbounded volleyball


class _Facts(NamedTuple):
    """What is compared between two ticks; the reader changes one GameState in place."""
    is_live: bool
    score: List[int]
    caught_by: Optional[int]
    balls: Dict[str, _BallFacts]
    cooldowns: Dict[str, float]
    knocked_out: Dict[str, bool]
    contacts: Dict[str, List[str]]


def _facts_of(state: GameState) -> _Facts:
    players = state.players
    return _Facts(
        bool(state.is_game_live), list(state.score), state.flag_catched_team,
        {ball_id: _BallFacts(ball.holder_id, ball.possession_team, ball.turnover_to_player is not None,
                             bool(getattr(ball, 'is_dead', False)) or getattr(ball, 'inbounder', None) is not None) for ball_id, ball in state.balls.items()},
        {player_id: player.catch_cooldown for player_id, player in players.items()},
        {player_id: bool(player.is_knocked_out) for player_id, player in players.items()},
        {player_id: list(player.in_contact_player_ids) for player_id, player in players.items() if player.in_contact_player_ids},
    )


def _distance(a, b) -> float:
    return math.hypot(a.position.x - b.position.x, a.position.y - b.position.y)


class ReplayStats:
    """Counts the statistics of a game from its logged states. Call tick() for every one, in order."""

    def __init__(self, state: GameState):
        self.state = state
        self.user_by_player: Dict[str, str] = {}
        self.user_names: Dict[str, str] = {}
        self.has_tackles = False
        self.stats = MatchStats(state, lambda: self.user_by_player, Config.STATS_FLAG_RUNNER_DISTANCE)
        self._numbers = self._player_numbers({})
        self._before: Optional[_Facts] = None

    # ---- what the log has beside the states ----

    def set_names(self, event: dict) -> None:
        """Take over who steers whom from a `names` event of the log (RoomJsonlLogger._log_replay_events)."""
        human_names = event['human_names']
        # Logs from before the replay had statistics do not have the ids of the users, only their names.
        self.user_by_player = dict(event.get('users', human_names))
        for player_id, user_id in self.user_by_player.items():
            self.user_names[user_id] = human_names.get(player_id, '')
        slots = event.get('slots')
        if slots is None: # the look of a computer player is chosen by its slot
            slots = {player_id: look['key'] for player_id, look in event['looks'].items() if look['key'] != player_id}
        self._numbers = self._player_numbers(slots)

    def _player_numbers(self, slots: Dict[str, str]) -> Dict[str, int]:
        """
        The number of each player within their team and position, from their lobby slots (team_a_chaser_1).
        Players without a known slot get the numbers left over; seekers have none.
        """
        numbers = {player_id: int(slot_id.rsplit('_', 1)[1]) for player_id, slot_id in slots.items()}
        used = defaultdict(set)
        for player_id, number in numbers.items():
            player = self.state.players.get(player_id)
            if player is not None:
                used[player.team, player.role].add(number)
        for player in self.state.players.values():
            if player.id in numbers or player.role == PlayerRole.SEEKER:
                continue
            taken = used[player.team, player.role]
            numbers[player.id] = next(number for number in range(1, len(taken) + 2) if number not in taken)
            taken.add(numbers[player.id])
        return numbers

    # ---- counting ----

    def tick(self, state: GameState, tackling: Collection[str], tackled: Collection[str]) -> bool:
        """
        Count the tick that led to `state`. `tackling` and `tackled` are the ids of its `extras`.
        Returns whether anything happened, beside the times and distances that always go on.
        """
        self.state = self.stats.state = state
        before, now = self._before, _facts_of(state)
        self._before = now
        # in the order of GameLogic.update; one can also throw in the pause after a catch
        thrown = self._count_throws(before, now) if before is not None else {}
        happened = bool(thrown)
        if before is not None and before.is_live:
            happened |= self._count_tackles(before, now, tackling, tackled)
            if now.caught_by is not None and before.caught_by is None:
                self._count_catch(now.caught_by)
                happened = True
            happened |= self._count_beats(before, now, thrown)
            happened |= self._count_pickups(before, now)
            brief_holder = self._count_brief_pickup(before, now, thrown)
            happened |= brief_holder is not None
            happened |= self._count_goals(before, now, thrown, brief_holder)
        if before is None or before.is_live: # the clock stands still in the pause after a catch
            self.stats.end_tick(tick_time_seconds())
        return happened

    def _count_throws(self, before: _Facts, now: _Facts) -> Dict[str, str]:
        """Returns ball id -> id of the thrower."""
        thrown = {}
        for ball_id, ball in now.balls.items():
            holder_id = before.balls[ball_id].holder_id
            if holder_id == ball.holder_id and holder_id is not None:
                continue
            state_ball = self.state.balls[ball_id]
            # A turnover takes the ball away with the same cooldown as a throw.
            thrower_id = state_ball.previous_thrower_id
            if ball.is_in_turnover or thrower_id is None or now.cooldowns.get(thrower_id, 0) <= before.cooldowns.get(thrower_id, 0):
                continue
            thrower = self.state.players[thrower_id]
            if holder_id is None:
                # caught and thrown on within one tick; the cooldown can be from another ball
                if ball.holder_id is not None or any(b.holder_id == thrower_id for b in before.balls.values()):
                    continue
                self.stats.on_pickup(thrower, state_ball)
            elif holder_id != thrower_id:
                continue
            self.stats.on_throw(thrower, state_ball)
            thrown[ball_id] = thrower_id
        return thrown

    def _count_pickups(self, before: _Facts, now: _Facts) -> bool:
        happened = False
        for ball_id, ball in now.balls.items():
            if ball.holder_id is not None and ball.holder_id != before.balls[ball_id].holder_id:
                self.stats.on_pickup(self.state.players[ball.holder_id], self.state.balls[ball_id])
                happened = True
        return happened

    def _count_brief_pickup(self, before: _Facts, now: _Facts, thrown: Dict[str, str]) -> Optional[Player]:
        """
        Find who picked up the volleyball and lost it in the same tick, by a goal, a beat or out of bounds:
        whoever can pick it up and touches it has done so (VolleyballLogic._check_volleyball_possessions).
        """
        volleyball = self.state.volleyball
        ball = before.balls[volleyball.id]
        if ball.holder_id is not None or volleyball.holder_id is not None or volleyball.id in thrown or ball.is_in_turnover:
            return None
        has_scored = now.score != before.score and now.caught_by == before.caught_by
        if ball.is_unplayable or not (has_scored or volleyball.inbounder is not None or any(now.knocked_out[i] and not was for i, was in before.knocked_out.items())):
            return None
        for player in sorted(self.state.players.values(), key=lambda player: _distance(player, volleyball)):
            if _distance(player, volleyball) >= player.radius + volleyball.radius:
                return None
            if player.role not in (PlayerRole.CHASER, PlayerRole.KEEPER) or before.knocked_out[player.id] or player.catch_cooldown > 0:
                continue
            if has_scored or volleyball.inbounder is not None or player.is_knocked_out:
                self.stats.on_pickup(player, volleyball)
                return player
            return None
        return None

    def _count_tackles(self, before: _Facts, now: _Facts, tackling: Iterable[str], tackled: Collection[str]) -> bool:
        players = self.state.players
        happened = False
        for tackler_id in tackling:
            # those of a tap on the button are from before the tick
            contacts = now.contacts.get(tackler_id, []) + before.contacts.get(tackler_id, [])
            carrier_id = next((i for i in contacts if i in tackled and players[i].team != players[tackler_id].team), None)
            if carrier_id is not None:
                self.stats.on_tackle(players[tackler_id], players[carrier_id])
                happened = True
        return happened

    def _count_catch(self, team: int) -> None:
        seekers = [p for p in self.state.players.values() if p.role == PlayerRole.SEEKER and p.team == team]
        if seekers:
            self.stats.on_catch(min(seekers, key=lambda seeker: _distance(seeker, self.state.flag_runner)))

    def _count_beats(self, before: _Facts, now: _Facts, thrown: Dict[str, str]) -> bool:
        happened = False
        for player_id, is_knocked_out in now.knocked_out.items():
            if not is_knocked_out or before.knocked_out[player_id]:
                continue
            player = self.state.players[player_id]
            dodgeballs = [ball for ball in self.state.dodgeballs if self._can_have_beaten(ball.id, player, before, thrown)]
            dodgeball = min(dodgeballs, key=lambda ball: _distance(ball, player), default=None)
            # Penalties send players back to their hoops as well.
            if dodgeball is not None and _distance(dodgeball, player) <= MAX_BEAT_DISTANCE:
                self.stats.on_beat(dodgeball)
                happened = True
        return happened

    @staticmethod
    def _can_have_beaten(ball_id: str, player: Player, before: _Facts, thrown: Dict[str, str]) -> bool:
        """Whether an opponent of `player` had thrown this dodgeball."""
        ball = before.balls[ball_id]
        return (ball.holder_id is None or ball_id in thrown) and not ball.is_in_turnover and ball.possession_team not in (None, player.team)

    def _count_goals(self, before: _Facts, now: _Facts, thrown: Dict[str, str], brief_holder: Optional[Player]) -> bool:
        if now.caught_by is not None and before.caught_by is None:
            return False # these are the points for the catch
        volleyball = self.state.volleyball
        happened = False
        for team in (0, 1):
            if now.score[team] <= before.score[team]:
                continue
            # MatchStats asks for the holder, who has lost the ball by the end of the tick
            held_by = brief_holder.id if brief_holder is not None else None if volleyball.id in thrown else before.balls[volleyball.id].holder_id
            holder_id, volleyball.holder_id = volleyball.holder_id, held_by
            self.stats.on_goal(team, volleyball)
            volleyball.holder_id = holder_id
            happened = True
        return happened

    # ---- for the clients ----

    def message(self) -> dict:
        """The numbers at this moment, in the form of GameRoom.stats_message. Tackles are None if the log has none."""
        message = self.stats.message()
        for player_id, line in message['players'].items():
            line['number'] = self._numbers.get(player_id)
        for user_id, line in message['users'].items():
            line['name'] = self.user_names.get(user_id, '')
        if not self.has_tackles:
            for line in [*message['teams'], *message['players'].values(), *message['users'].values()]:
                line['tackles'] = line['tackled'] = None
        return message


def changed_values(before: Optional[dict], now: dict) -> dict:
    """What of the nested dict `now` is not the same in `before`; keys are never removed."""
    if before is None:
        return now
    changes = {}
    for key, value in now.items():
        if key not in before:
            changes[key] = value
        elif value != before[key]:
            changes[key] = changed_values(before[key], value) if isinstance(value, dict) else value
    return changes
