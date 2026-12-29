"""
Statistics of a match, per player on the pitch and per user.

MatchStats only watches: GameLogic tells it what happens (GameLogic.set_stats), and it neither changes
the game state nor draws random numbers, so a game runs the same with and without it. An event counts for
the player on the pitch, whoever steers it, and for the user steering that player at that moment. The numbers
of a team are the sums of its players, except possession, dodgeball control and own goals.
"""
import math
from dataclasses import dataclass, field, fields
from typing import Callable, Dict, List, Optional, Set, Tuple

from core.entities import Ball, BallType, Player, PlayerRole
from core.game_state import GameState


@dataclass
class StatLine:
    """The counts of one player or user. Times in game seconds, distances in m."""
    goals: int = 0
    catches: int = 0                 # flag catches
    volleyball_time: float = 0.0     # holding the volleyball
    volleyball_throws: int = 0
    volleyball_throws_ended: int = 0 # of these, the ones that are not in the air anymore
    volleyball_throws_accurate: int = 0
    dodgeball_time: float = 0.0      # holding a dodgeball
    dodgeball_throws: int = 0
    dodgeball_throws_ended: int = 0
    dodgeball_throws_accurate: int = 0
    knockouts: int = 0               # opponents beaten
    distance: float = 0.0
    tackles: int = 0
    tackled: int = 0
    flag_runner_time: float = 0.0    # as a seeker close to the flag runner
    played_time: float = 0.0         # on the pitch, for a user: while steering
    possession_reference: float = 0.0 # time in which either team had the volleyball, for a user: while steering

    def add(self, other: 'StatLine') -> None:
        for item in fields(self):
            setattr(self, item.name, getattr(self, item.name) + getattr(other, item.name))

    def message(self) -> dict:
        """The numbers as shown to the players: shares from 0 to 1, None without anything to take a share of."""
        return {
            "goals": self.goals,
            "catches": self.catches,
            "volleyball_possession": _share(self.volleyball_time, self.possession_reference),
            "volleyball_throws": self.volleyball_throws,
            "volleyball_accuracy": _share(self.volleyball_throws_accurate, self.volleyball_throws_ended),
            "dodgeball_time": round(self.dodgeball_time, 1),
            "dodgeball_throws": self.dodgeball_throws,
            "dodgeball_accuracy": _share(self.dodgeball_throws_accurate, self.dodgeball_throws_ended),
            "knockouts": self.knockouts,
            "distance": round(self.distance, 1),
            "tackles": self.tackles,
            "tackled": self.tackled,
            "flag_runner_time": round(self.flag_runner_time, 1),
        }


@dataclass
class UserStats:
    """What a user did with all players they steered."""
    line: StatLine = field(default_factory=StatLine)
    team: int = 0 # the one they played for last
    roles: Set[str] = field(default_factory=set)


@dataclass
class _Throw:
    """A ball on its way: whose throw it was, and whether its accuracy is settled."""
    player_id: str
    team: int
    lines: List[StatLine]
    settled: bool = False


def _share(part: float, whole: float) -> Optional[float]:
    return round(part / whole, 4) if whole > 0 else None


class MatchStats:
    """
    Counts the statistics of a running match.

    Attributes:
        players: Player id -> StatLine.
        users: User id -> UserStats, for everybody who has steered a player.
    """

    def __init__(self, game_state: GameState, user_by_player: Callable[[], Dict[str, str]], flag_runner_distance: float = 2.0):
        """
        Args:
            game_state: The state of the match, with all players in it.
            user_by_player: Returns player id -> id of the user steering that player right now.
            flag_runner_distance: Up to this distance (m, between the centres) a seeker counts as at the flag runner.
        """
        self.state = game_state
        self.user_by_player = user_by_player
        self.flag_runner_distance = flag_runner_distance
        self.players: Dict[str, StatLine] = {player_id: StatLine() for player_id in game_state.players}
        self.users: Dict[str, UserStats] = {}
        teams = (game_state.team_0, game_state.team_1)
        self.goals: Dict[int, int] = {team: 0 for team in teams}
        self.possession_time: Dict[int, float] = {team: 0.0 for team in teams}
        self.control_time: Dict[int, float] = {team: 0.0 for team in teams} # two dodgeballs
        self._time = 0.0 # game seconds counted so far
        self._throws: Dict[str, _Throw] = {}                 # ball id -> its throw
        self._tackle_times: Dict[Tuple[str, str], float] = {} # (tackler, carrier) -> _time of the last contact
        self._positions: Dict[str, Tuple[float, float]] = {}

    def _lines(self, player: Player) -> List[StatLine]:
        """The lines an event of `player` counts in: their own and the one of the user steering them."""
        return self._lines_of(player, self.user_by_player())

    def _lines_of(self, player: Player, user_by_player: Dict[str, str]) -> List[StatLine]:
        lines = [self.players.setdefault(player.id, StatLine())]
        user_id = user_by_player.get(player.id)
        if user_id is not None:
            user = self.users.setdefault(user_id, UserStats())
            user.team = player.team
            user.roles.add(player.role.value)
            lines.append(user.line)
        return lines

    # ---- events, called by the game logic ----

    def on_throw(self, player: Player, ball: Ball) -> None:
        """`player` threw `ball`."""
        self._settle(ball, accurate=False) # not expected: the last throw ended with the pickup
        lines = self._lines(player)
        for line in lines:
            if ball.ball_type == BallType.VOLLEYBALL:
                line.volleyball_throws += 1
            else:
                line.dodgeball_throws += 1
        self._throws[ball.id] = _Throw(player.id, player.team, lines)

    def on_pickup(self, player: Player, ball: Ball) -> None:
        """`player` caught or picked up `ball`: a throw to a teammate was accurate."""
        throw = self._throws.get(ball.id)
        if throw is not None:
            self._settle(ball, accurate=player.team == throw.team and player.id != throw.player_id)
            del self._throws[ball.id]

    def on_goal(self, team: int, volleyball: Ball) -> None:
        """
        `team` scored. Call it while the volleyball still has its holder. The goal belongs to the holder or
        the last thrower; an own goal only counts for the team.
        """
        self.goals[team] += 1
        holder = self.state.players.get(volleyball.holder_id) if volleyball.holder_id is not None else None
        throw = self._throws.get(volleyball.id)
        if holder is not None:
            if holder.team == team:
                for line in self._lines(holder):
                    line.goals += 1
        elif throw is not None:
            if throw.team == team:
                for line in throw.lines:
                    line.goals += 1
            self._settle(volleyball, accurate=throw.team == team)
        self._throws.pop(volleyball.id, None)

    def on_beat(self, dodgeball: Ball) -> None:
        """`dodgeball` knocked out an opponent of its thrower; it can hit more of them."""
        throw = self._throws.get(dodgeball.id)
        if throw is not None:
            for line in throw.lines:
                line.knockouts += 1
            self._settle(dodgeball, accurate=True)

    def on_tackle(self, tackler: Player, carrier: Player) -> None:
        """
        `tackler` tackles `carrier`. Holding on calls this every tick, which is one tackle, also with
        breaks as short as those of the stalled volleyball rule.
        """
        now = self._time
        last = self._tackle_times.get((tackler.id, carrier.id))
        self._tackle_times[(tackler.id, carrier.id)] = now
        if last is not None and now - last <= self.state.stalled_volleyball_tackle_grace:
            return
        for line in self._lines(tackler):
            line.tackles += 1
        for line in self._lines(carrier):
            line.tackled += 1

    def on_catch(self, seeker: Player) -> None:
        """`seeker` caught the flag."""
        for line in self._lines(seeker):
            line.catches += 1

    def _settle(self, ball: Ball, accurate: bool) -> None:
        """Decide once whether the throw of `ball` was accurate."""
        throw = self._throws.get(ball.id)
        if throw is None or throw.settled:
            return
        throw.settled = True
        for line in throw.lines:
            if ball.ball_type == BallType.VOLLEYBALL:
                line.volleyball_throws_ended += 1
                line.volleyball_throws_accurate += accurate
            else:
                line.dodgeball_throws_ended += 1
                line.dodgeball_throws_accurate += accurate

    # ---- every tick ----

    def end_tick(self, dt: float) -> None:
        """Count times and distances, and end the throws of balls that are out of play now."""
        self._time += dt
        state = self.state
        volleyball = state.volleyball
        for ball in ([volleyball] if volleyball is not None else []) + state.dodgeballs:
            if ball.id in self._throws and ball.holder_id is None and self._is_out_of_play(ball):
                self._settle(ball, accurate=False)
                del self._throws[ball.id]

        # The team stays in possession of its own throw until the others get it.
        has_possession = volleyball is not None and volleyball.possession_team in self.possession_time and not self._is_out_of_play(volleyball)
        if has_possession:
            self.possession_time[volleyball.possession_team] += dt
        for team in self.control_time:
            if sum(ball.possession_team == team and ball.turnover_to_player is None for ball in state.dodgeballs) >= 2:
                self.control_time[team] += dt

        user_by_player = self.user_by_player()
        for player in state.players.values():
            if player.role == PlayerRole.SEEKER and not state.seeker_on_pitch:
                self._positions.pop(player.id, None)
                continue
            x, y = player.position.x, player.position.y
            last_x, last_y = self._positions.get(player.id, (x, y))
            self._positions[player.id] = (x, y)
            distance = math.hypot(x - last_x, y - last_y)
            at_flag_runner = (
                player.role == PlayerRole.SEEKER and state.flag_runner_on_pitch
                and math.hypot(x - state.flag_runner.position.x, y - state.flag_runner.position.y) <= self.flag_runner_distance
            )
            for line in self._lines_of(player, user_by_player):
                line.played_time += dt
                line.distance += distance
                if has_possession:
                    line.possession_reference += dt
                    if volleyball.holder_id == player.id:
                        line.volleyball_time += dt
                if player.role == PlayerRole.BEATER and player.has_ball:
                    line.dodgeball_time += dt
                if at_flag_runner:
                    line.flag_runner_time += dt

    @staticmethod
    def _is_out_of_play(ball: Ball) -> bool:
        """Whether nobody can catch the ball right now, or (dodgeball) beat with it."""
        if ball.turnover_to_player is not None:
            return True
        if ball.ball_type == BallType.VOLLEYBALL:
            return ball.is_dead or ball.inbounder is not None
        return ball.possession_team is None

    # ---- for the clients ----

    def message(self) -> dict:
        """
        teams: the numbers of team 0 and team 1; players: player id -> role, team and numbers;
        users: user id -> roles, team and numbers. The numbers are those of StatLine.message(), for the
        teams with dodgeball_control in addition.
        """
        teams = []
        for team in self.possession_time:
            line = StatLine()
            for player_id, player_line in self.players.items():
                if self.state.players[player_id].team == team:
                    line.add(player_line)
            teams.append({
                **line.message(),
                "goals": self.goals[team],
                "volleyball_possession": _share(self.possession_time[team], sum(self.possession_time.values())),
                "dodgeball_control": _share(self.control_time[team], sum(self.control_time.values())),
            })
        return {
            "game_time": self.state.game_time,
            "teams": teams,
            "players": {
                player_id: {"team": self.state.players[player_id].team, "role": self.state.players[player_id].role.value, **line.message()}
                for player_id, line in self.players.items()
            },
            "users": {
                user_id: {"team": user.team, "roles": sorted(user.roles), **user.line.message()}
                for user_id, user in self.users.items()
            },
        }
