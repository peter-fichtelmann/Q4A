"""The start of a game by the rulebook (3.2): line-up, choice of the starting positions, ready checks and the referee's calls."""
import logging
import random
from typing import Dict, List, Optional, Set, Tuple

from core.entities import Player, PlayerRole
from core.game_logic.game_logic import GameLogic

BASE_LOGGER = logging.getLogger('quadball.game_startup')


class GameStartup:
    """
    Runs before the first GameLogic.update of a game: while `is_active`, the server calls `update`
    instead of the game logic and the computer players, so the game clock stands still.

    The players line up on the starting sideline (y = 0). The designated runners have fixed positions.
    The others choose their x position in the order of the rules: first the player of each team starting
    in the opponents' half, then everybody else in their own half. Then the players of team 0 and of
    team 1 confirm that they are ready, and the referee calls "Sticks down!", "Ready!" and "Sticks up!".

    Players do not interact with each other here, so there are no false starts and no penalties.
    Lengths are in m. Times are in real seconds, except for `dt_game`.

    Phases, in this order:
        waiting:     the game pages of the humans are still loading
        offensive:   the players starting in the opponents' half choose their position
        remaining:   all others except the runners choose their position
        ready_0/1:   the humans of team 0 / 1 confirm that they are ready
        quiet:       a short silence before the calls, the clients fade out their music
        sticks_down: "Sticks down!" was called
        ready_call:  "Ready!" was called
        sticks_up:   "Sticks up!" was called, the game runs (is_active is False)
    """

    WAITING = 'waiting'
    OFFENSIVE = 'offensive'
    REMAINING = 'remaining'
    READY_0 = 'ready_0'
    READY_1 = 'ready_1'
    QUIET = 'quiet'
    STICKS_DOWN = 'sticks_down'
    READY_CALL = 'ready_call'
    STICKS_UP = 'sticks_up'
    PHASES = [WAITING, OFFENSIVE, REMAINING, READY_0, READY_1, QUIET, STICKS_DOWN, READY_CALL, STICKS_UP]

    # Seen from team 0 (own hoops at low x): where players without a choice of their own like to start
    _PREFERRED_X_OFFENSIVE = 35.0
    _PREFERRED_X = {PlayerRole.KEEPER: [13.5], PlayerRole.BEATER: [19.0, 11.0], PlayerRole.CHASER: [26.0, 22.0, 16.5]}
    _PREFERRED_X_SPREAD = 1.0 # computer players choose at random within this distance

    def __init__(self,
                 game_logic: GameLogic,
                 volleyball_runners: Dict[int, str],
                 dodgeball_runners: Dict[int, str],
                 offensive_players: Dict[int, str],
                 time_limit: Optional[float] = 20.0,
                 runner_line_y: float = 8.25,
                 runner_zone_x: float = 2.0,
                 runner_midline_distance: float = 0.5,
                 keeper_line_distance: float = 1.5,
                 opponent_distance: float = 1.0,
                 call_interval: float = 2.0,
                 quiet_time: float = 1.5,
                 connect_time_limit: float = 10.0,
                 disconnect_grace: float = 3.0,
                 cpu_choice_time: float = 1.0,
                 min_ready_time: float = 1.5):
        """
        Line everybody up. The seekers stay where they are.

        Args:
            game_logic: Logic of the game that starts, used for its state and the player movement.
            volleyball_runners: Team -> id of the player starting at the volleyball runner starting line.
            dodgeball_runners: Team -> id of the player running for the dodgeball on the midline.
            offensive_players: Team -> id of the chaser/keeper starting in the opponents' half.
            time_limit: Time to choose a position and to confirm being ready. None: no limit.
            runner_line_y: y of the volleyball runner starting line.
            runner_zone_x: The starting runner zone reaches this far from the midline to both sides.
            runner_midline_distance: Distance of a runner's inside shoulder to the midline.
            keeper_line_distance: Distance of a player in the opponents' half to the keeper zone line.
            opponent_distance: Shoulder to shoulder distance between opponents on the starting sideline.
            call_interval: Time between the calls of the referee.
            quiet_time: Time between the last team being ready and the first call.
            connect_time_limit: Longest wait for humans who have not opened the game page yet.
            disconnect_grace: A human away for longer than this is not waited for anymore.
            cpu_choice_time: Computer players set their position this long after they may choose it.
            min_ready_time: Shortest time a team is asked whether it is ready.
        """
        self.logic = game_logic
        self.state = game_logic.state
        self.volleyball_runners = volleyball_runners
        self.dodgeball_runners = dodgeball_runners
        self.offensive_players = offensive_players
        self.time_limit = time_limit
        self.runner_line_y = runner_line_y
        self.runner_zone_x = runner_zone_x
        self.runner_midline_distance = runner_midline_distance
        self.keeper_line_distance = keeper_line_distance
        self.opponent_distance = opponent_distance
        self.call_interval = call_interval
        self.quiet_time = quiet_time
        self.connect_time_limit = connect_time_limit
        self.disconnect_grace = disconnect_grace
        self.cpu_choice_time = cpu_choice_time
        self.min_ready_time = min_ready_time

        self.phase = self.WAITING
        self.phase_time = 0.0
        self.choosing_ids: List[str] = []    # players that have not set their position yet, of the current phase
        self.fixed_ids: Set[str] = set()     # players on the starting sideline whose position is set
        self.ready_ids: Set[str] = set()     # humans that confirmed being ready
        self._human_ids: Set[str] = set()    # players steered by a human who is there
        self._away_time: Dict[str, float] = {}
        self._target_x: Dict[str, float] = {} # where the computer players of the current phase want to start
        self._place_players()

    # ---- line-up ----

    @property
    def is_active(self) -> bool:
        """False once "Sticks up!" was called."""
        return self.phase != self.STICKS_UP

    def _field_players(self) -> List[Player]:
        return [player for player in self.state.players.values() if player.role != PlayerRole.SEEKER]

    def _mirror(self, team: int, x: float) -> float:
        """x of a position given as seen from team 0."""
        return x if team == self.state.team_0 else self.state.boundaries_x[1] - x

    def _put(self, player: Player, x: float, y: float) -> None:
        """Put a player at rest at (x, y)."""
        player.position.x = player.previous_position.x = x
        player.position.y = player.previous_position.y = y
        player.velocity.x = player.velocity.y = 0.0
        player.direction.x = player.direction.y = 0.0
        player.is_holding_tackle = False

    def _place_players(self) -> None:
        """Runners at their fixed positions, everybody else where they may start by default."""
        for team in (self.state.team_0, self.state.team_1):
            for runner_id, on_runner_line in ((self.volleyball_runners[team], True), (self.dodgeball_runners[team], False)):
                runner = self.state.players[runner_id]
                x = self._mirror(team, self.state.midline_x - self.runner_midline_distance - runner.radius)
                y = self.runner_line_y if on_runner_line else 2 * runner.radius
                self._put(runner, x, y - runner.radius)
                if not on_runner_line:
                    self.fixed_ids.add(runner_id)
        for team in (self.state.team_0, self.state.team_1):
            preferred = {role: list(positions) for role, positions in self._PREFERRED_X.items()}
            for player in self._field_players():
                if player.team != team or self.is_runner(player.id):
                    continue
                if player.id == self.offensive_players[team]:
                    x = self._PREFERRED_X_OFFENSIVE
                else:
                    positions = preferred[player.role]
                    x = positions.pop(0) if len(positions) > 1 else positions[0]
                self._put(player, self._mirror(team, x), player.radius)

    def is_runner(self, player_id: str) -> bool:
        """Whether the player is a designated runner."""
        return player_id in self.volleyball_runners.values() or player_id in self.dodgeball_runners.values()

    # ---- where a player may start ----

    def allowed_intervals(self, player: Player) -> List[Tuple[float, float]]:
        """
        The x ranges for the centre of `player` on the starting sideline: outside the starting runner zone and off
        the players that are set already; in the opponents' half also away from the keeper zone line.
        """
        state, radius = self.state, player.radius
        margin = self.runner_zone_x + radius
        if player.id == self.offensive_players[player.team]:
            line_margin = self.keeper_line_distance + radius
            keeper_line_x = state.boundaries_x[1] - state.keeper_zone_x_0
            intervals = [(state.midline_x + margin, keeper_line_x - line_margin),
                         (keeper_line_x + line_margin, state.boundaries_x[1] - radius)]
        else:
            intervals = [(state.boundaries_x[0] + radius, state.midline_x - margin)]
        if player.team != state.team_0:
            intervals = [(self._mirror(1, high), self._mirror(1, low)) for low, high in reversed(intervals)]
        for other_id in self.fixed_ids:
            if other_id == player.id:
                continue
            other = state.players[other_id]
            distance = radius + other.radius + (self.opponent_distance if other.team != player.team else 0.0)
            low_end, high_start = other.position.x - distance, other.position.x + distance
            cut = []
            for low, high in intervals:
                cut += [(low, min(high, low_end)), (max(low, high_start), high)]
            intervals = [(low, high) for low, high in cut if low <= high]
        return intervals

    def is_allowed(self, player: Player) -> bool:
        """Whether `player` may start where they are now."""
        return any(low - 1e-6 <= player.position.x <= high + 1e-6 for low, high in self.allowed_intervals(player))

    def nearest_allowed(self, player: Player, x: Optional[float] = None) -> float:
        """The allowed x closest to `x` (default: where the player is)."""
        x = player.position.x if x is None else x
        candidates = [min(max(x, low), high) for low, high in self.allowed_intervals(player)]
        return min(candidates, key=lambda candidate: abs(candidate - x), default=x)

    # ---- input ----

    def confirm(self, player_id: str) -> bool:
        """
        The human steering `player_id` sets the position where the player is, or says that they are ready,
        whatever is asked right now. Returns False if nothing is asked from them or the position is not allowed.
        """
        player = self.state.players.get(player_id)
        if player is None:
            return False
        if player_id in self.choosing_ids:
            if not self.is_allowed(player):
                return False
            self._fix(player, player.position.x)
            return True
        if self.phase == f'ready_{player.team}' and player_id in self._human_ids:
            self.ready_ids.add(player_id)
            return True
        return False

    def _fix(self, player: Player, x: float) -> None:
        """Set the starting position of a player who is choosing."""
        self._put(player, x, player.radius)
        self.choosing_ids.remove(player.id)
        self.fixed_ids.add(player.id)

    # ---- course ----

    def update(self, dt_game: float, dt_real: float, human_ids: Set[str], connected_ids: Set[str]) -> None:
        """
        Advance the startup by one tick.

        Args:
            dt_game: Game seconds of the tick, for the movement of the players choosing their position.
            dt_real: Real seconds of the tick, for all time limits.
            human_ids: Ids of the players that belong to a human.
            connected_ids: The ones of them whose human is connected right now.
        """
        if not self.is_active:
            return
        self.phase_time += dt_real
        for player_id in human_ids:
            self._away_time[player_id] = 0.0 if player_id in connected_ids else self._away_time.get(player_id, self.disconnect_grace) + dt_real
        self._human_ids = {player_id for player_id in human_ids if self._away_time[player_id] <= self.disconnect_grace}

        if self.phase == self.WAITING:
            if human_ids <= connected_ids or self.phase_time >= self.connect_time_limit:
                self._next_phase()
        elif self.phase in (self.OFFENSIVE, self.REMAINING):
            self._update_choices(dt_game)
            if not self.choosing_ids:
                self._next_phase()
        elif self.phase in (self.READY_0, self.READY_1):
            if (self.phase_time >= self.min_ready_time and not self._not_ready_ids()) or self._is_time_up():
                self._next_phase()
        elif self.phase_time >= (self.quiet_time if self.phase == self.QUIET else self.call_interval) - 1e-6:
            self._next_phase()

    def _is_time_up(self) -> bool:
        return self.time_limit is not None and self.phase_time >= self.time_limit

    def _not_ready_ids(self) -> List[str]:
        """Humans of the team asked right now that have not confirmed being ready."""
        return [player.id for player in self._field_players()
                if player.id in self._human_ids and self.phase == f'ready_{player.team}' and player.id not in self.ready_ids]

    def _next_phase(self) -> None:
        self.phase = self.PHASES[self.PHASES.index(self.phase) + 1]
        self.phase_time = 0.0
        self._target_x = {}
        if self.phase == self.OFFENSIVE:
            self.choosing_ids = list(self.offensive_players.values())
        elif self.phase == self.REMAINING:
            self.choosing_ids = [player.id for player in self._field_players()
                                 if player.id not in self.fixed_ids and not self.is_runner(player.id)]
        elif self.phase == self.STICKS_UP:
            self.state.throw_charges.clear()
        BASE_LOGGER.info("Startup phase: %s", self.phase)

    def _update_choices(self, dt: float) -> None:
        """Move the players that are choosing, and set the ones that are done or out of time."""
        for player_id in list(self.choosing_ids):
            player = self.state.players[player_id]
            if self._is_time_up():
                self._fix(player, self.nearest_allowed(player))
            elif player_id in self._human_ids:
                player.direction.y = 0.0
                self.logic.basic_logic.update_player_velocity(player, dt)
                player.velocity.y = 0.0
                self._move_x(player, player.velocity.x * dt)
            else:
                self._update_cpu_choice(player, dt)

    def _update_cpu_choice(self, player: Player, dt: float) -> None:
        """Walk to a spot near the default position and take it, or the closest allowed one."""
        if player.id not in self._target_x:
            spread = self._PREFERRED_X_SPREAD
            self._target_x[player.id] = player.position.x + random.uniform(-spread, spread)
        # others may have taken the spot meanwhile
        target_x = self.nearest_allowed(player, self._target_x[player.id])
        step = target_x - player.position.x
        max_step = player.max_speed * dt
        if abs(step) <= max_step and self.phase_time >= self.cpu_choice_time:
            self._fix(player, target_x)
            return
        player.velocity.x = max(-max_step, min(max_step, step)) / dt
        self._move_x(player, player.velocity.x * dt)

    def _move_x(self, player: Player, step: float) -> None:
        """Move a player along the sideline, at most to the corners of the pitch."""
        low, high = self.state.boundaries_x[0] + player.radius, self.state.boundaries_x[1] - player.radius
        x = player.position.x + step
        player.previous_position.x = player.position.x
        player.position.x = min(max(x, low), high)
        if player.position.x != x:
            player.velocity.x = 0.0

    # ---- for the clients ----

    def _role_of(self, player: Player) -> str:
        if player.id in self.volleyball_runners.values():
            return 'volleyball_runner'
        if player.id in self.dodgeball_runners.values():
            return 'dodgeball_runner'
        return 'offensive' if player.id in self.offensive_players.values() else 'remaining'

    def message(self) -> dict:
        """
        The `startup` message for the clients:
            phase, seconds_left (None without a time limit)
            roles: player id -> volleyball_runner | dodgeball_runner | offensive | remaining
            choosing: id of each player choosing their position -> whether it is allowed where they are
            zones: team -> allowed x ranges of its players that are choosing
            waiting_for: ids of the humans that have not confirmed being ready
            runner_line: y and half length of the volleyball runner starting line
        """
        choosing = [self.state.players[player_id] for player_id in self.choosing_ids]
        seconds_left = None
        if self.time_limit is not None and self.phase in (self.OFFENSIVE, self.REMAINING, self.READY_0, self.READY_1):
            seconds_left = max(0, int(self.time_limit - self.phase_time + 0.999))
        return {
            "type": "startup",
            "phase": self.phase,
            "seconds_left": seconds_left,
            "roles": {player.id: self._role_of(player) for player in self._field_players()},
            "choosing": {player.id: self.is_allowed(player) for player in choosing},
            "zones": {str(player.team): [list(interval) for interval in self.allowed_intervals(player)] for player in choosing},
            "waiting_for": self._not_ready_ids(),
            "runner_line": {"y": self.runner_line_y, "half_length": self.runner_zone_x},
        }
