"""Attack beater tactic with one dodgeball: close beats from a backup position, then win the dodgeball back."""
from typing import TYPE_CHECKING, List, Optional, Set, Tuple

from core.entities import Player, Vector2
from core.game_logic.utility_logic import UtilityLogic
from computer_player.base_strategy import StepContext
from computer_player.moves.beater_tactic import BeaterTactic
from computer_player.moves.move import MoveStatus

if TYPE_CHECKING:
    from computer_player.computer_player_orchestrator import ComputerPlayerOrchestrator


class BeaterCherryPickClaim(BeaterTactic):
    """
    Attack beater tactic "cherry pick and claim": with one dodgeball, the loaded beater L holds a backup
    position between the midline and the opponent keeper zone, cherry-picks and wins its dodgeball back
    right away. L is the only participant; the team's other beater stays with the base strategy.

    Start: the team holds exactly one dodgeball and its loaded beater L is a free CPU beater.

    Hold: L stands in the x band from the midline + `band_margin` to the opponent keeper line - `band_margin`,
    `backup_distance` behind the volleyball on the line volleyball -> own centre hoop (backup against a
    counter attack), evading unloaded opponent beaters. It throws at an opponent chaser/keeper or unloaded
    beater within `cherry_pick_distance` and follows one within `follow_distance` while it stays in the band.
    Targets are not immune, not the volleyball holder, not already thrown at, have no loaded opponent beater
    within `protection_radius`, and L is closer to them (the rebound) than every other opponent beater by
    `recovery_margin`. Unlike the CherryPicker, L may throw the team's last dodgeball while the opponents
    hold two: the rebound then is the team's third dodgeball, which L claims.
    Rebound: for `rebound_duration` game seconds L runs to its thrown dodgeball, and claims the third
    dodgeball (immunity and free way) as soon as it is assigned to the team.

    Only L runs to that dodgeball; once it is dead and the free teammate reaches it first, the tactic ends
    and leaves both beaters to the DodgeballAssigner.

    Success: L holds a dodgeball again after the throw, or its teammate holds the thrown one or gets there first.
    Failure: L knocked out or losing its dodgeball without a throw, the rebound picked up by an opponent
    (unless a third dodgeball is assigned to the team), rebound timeout, or timeout.
    Aborted: also when the team holds two dodgeballs before the throw.
    """
    name = "beater_cherry_pick_claim"

    def __init__(self,
                 orchestrator: 'ComputerPlayerOrchestrator',
                 team: int,
                 participant_ids: List[str],
                 start_time: float,
                 max_duration: float = 20,
                 band_margin: float = 1.0,
                 backup_distance: float = 4.0,
                 evade_unloaded_beater_weight: float = 4.0,
                 cherry_pick_distance: float = 2.0,
                 follow_distance: float = 4.0,
                 protection_radius: float = 4.0,
                 recovery_margin: float = 1.0,
                 rebound_duration: float = 6.0,
                 positioning_boundary_buffer_distance: float = 2.0,
                 logger=None):
        """Store the loaded beater and the band, target and rebound criteria."""
        super().__init__(orchestrator, team, participant_ids, start_time, max_duration, positioning_boundary_buffer_distance, logger)
        self.beater_id = participant_ids[0]
        state = self.logic.state
        opponent_keeper_line = state.keeper_zone_x_1 if team == 0 else state.keeper_zone_x_0
        band = (state.midline_x + self.attack_direction * band_margin, opponent_keeper_line - self.attack_direction * band_margin)
        self.band_x: Tuple[float, float] = (min(band), max(band))
        self.backup_distance = backup_distance
        self.evade_unloaded_beater_weight = evade_unloaded_beater_weight
        self.squared_cherry_pick_distance = cherry_pick_distance ** 2
        self.squared_follow_distance = follow_distance ** 2
        self.squared_protection_radius = protection_radius ** 2
        self.recovery_margin = recovery_margin
        self.rebound_duration = rebound_duration
        self.thrown_ball_id: Optional[str] = None # set when the throw starts
        self.rebound_start: Optional[float] = None # set when the dodgeball leaves the hand

    @classmethod
    def try_start(cls,
                  orchestrator: 'ComputerPlayerOrchestrator',
                  ctx: StepContext,
                  team: int,
                  available_cpu_ids: Set[str],
                  forced: bool = False,
                  **params) -> Optional['BeaterCherryPickClaim']:
        """Start if the team holds exactly one dodgeball, by a free CPU beater."""
        if forced:
            if cls.request_problem(orchestrator, team, available_cpu_ids) is not None:
                return None
        elif not cls.team_can_start(orchestrator, ctx, team):
            return None
        state = orchestrator.logic.state
        beater_ids = orchestrator.rosters[team].beater_ids
        loaded = [state.players[player_id] for player_id in beater_ids if state.players[player_id].has_ball]
        if len(loaded) != 1 or not cls.steerable(loaded[0], available_cpu_ids):
            return None
        if orchestrator.logic.process_action_logic.is_charging_throw(loaded[0].id):
            return None
        move = cls(orchestrator, team, [loaded[0].id], ctx.game_time, **params)
        move.forced = forced
        return move

    @classmethod
    def request_problem(cls, orchestrator: 'ComputerPlayerOrchestrator', team: int, cpu_ids: Set[str]) -> Optional[str]:
        """One dodgeball, held by a CPU beater, is needed."""
        return cls.beater_problem(orchestrator, team, cpu_ids, loaded=1, both=False)

    def yields_to_pass_fetch(self) -> bool:
        """Before the throw a sure second dodgeball is worth more than a cherry pick."""
        return self.thrown_ball_id is None and not self.forced

    def chased_dodgeball(self):
        """The dodgeball L runs to after its throw: the team's third one, else the thrown one, else the closest free one. None if there is none."""
        if self.rebound_start is None:
            return None
        state = self.logic.state
        if state.third_dodgeball_team == self.team and state.third_dodgeball is not None:
            return state.balls[state.third_dodgeball]
        thrown_ball = state.balls[self.thrown_ball_id]
        if thrown_ball.holder_id is None:
            return thrown_ball
        beater = state.players[self.beater_id]
        return min(self.free_dodgeballs(), key=lambda ball: UtilityLogic._squared_distance(beater.position, ball.position), default=None)

    def chased_dodgeball_ids(self) -> Set[str]:
        """The dodgeball L runs to."""
        dodgeball = self.chased_dodgeball()
        return set() if dodgeball is None else {dodgeball.id}

    def _teammate_first(self, ctx: StepContext) -> bool:
        """Whether a free unloaded CPU teammate reaches the dead dodgeball L runs to before L, or claims it already."""
        state = self.logic.state
        beater = state.players[self.beater_id]
        dodgeball = self.chased_dodgeball()
        if dodgeball is None or dodgeball.possession_team is not None or beater.is_claiming:
            return False
        teammates = [state.players[player_id] for player_id in self.roster.beater_ids if player_id != self.beater_id and player_id in ctx.cpu_player_id_set]
        teammates = [player for player in teammates if not player.is_knocked_out and not player.has_ball]
        if not teammates:
            return False
        if any(player.is_claiming for player in teammates):
            return True
        _, _, times = self.orchestrator.interception_calculator.line_interception(
            moving_entity=dodgeball,
            intercepting_player_ids=[beater.id] + [player.id for player in teammates],
        )
        own_time = times.get(beater.id, float('inf'))
        return any(times.get(player.id, float('inf')) < own_time for player in teammates)

    def in_band(self, position: Vector2) -> bool:
        """Whether `position` is in the band between the midline and the opponent keeper zone."""
        return self.band_x[0] <= position.x <= self.band_x[1]

    def backup_spot(self, ctx: StepContext) -> Vector2:
        """`backup_distance` behind the volleyball towards the own centre hoop, x clamped into the band."""
        volleyball_position = ctx.anticipated_position_for(self.team)
        if volleyball_position is None:
            volleyball_position = self.logic.state.volleyball.position
        hoop = self.own_centre_hoop().position
        x = min(self.band_x[1], max(self.band_x[0], volleyball_position.x - self.attack_direction * self.backup_distance))
        if hoop.x == volleyball_position.x:
            fraction = 0.0
        else:
            fraction = min(1.0, max(0.0, (x - volleyball_position.x) / (hoop.x - volleyball_position.x)))
        return Vector2(x, volleyball_position.y + fraction * (hoop.y - volleyball_position.y))

    def target(self, beater: Player) -> Optional[Tuple[float, Player]]:
        """Closest valid cherry pick target within the follow distance, with its squared distance."""
        state = self.logic.state
        opponent_beaters = self.opponent_beaters()
        loaded_opponent_beaters = [player for player in opponent_beaters if player.has_ball]
        candidates = [state.players[player_id] for player_id in self.roster.opponent_chaser_keeper_ids]
        candidates += [player for player in opponent_beaters if not player.has_ball]
        best = None
        for candidate in candidates:
            if candidate.is_knocked_out or candidate.dodgeball_immunity or candidate.id == state.volleyball.holder_id:
                continue
            if candidate.id in self.throw_decider.pending_throws:
                continue
            squared_distance = UtilityLogic._squared_distance(beater.position, candidate.position)
            if squared_distance > self.squared_follow_distance or (best is not None and squared_distance >= best[0]):
                continue
            if any(UtilityLogic._squared_distance(candidate.position, other.position) < self.squared_protection_radius
                   for other in loaded_opponent_beaters):
                continue
            # recover the rebound: closer to the target than every other opponent beater by the margin
            distance = squared_distance ** 0.5
            if any(other.id != candidate.id and UtilityLogic._squared_distance(candidate.position, other.position) ** 0.5 < distance + self.recovery_margin
                   for other in opponent_beaters):
                continue
            best = (squared_distance, candidate)
        return best

    def _check_status(self, ctx: StepContext) -> None:
        """Success when the rebound is back; failure on a knockout, a lost rebound or the rebound timeout."""
        state = self.logic.state
        beater = state.players[self.beater_id]
        if beater.is_knocked_out:
            self.end(MoveStatus.FAILURE, "knocked_out")
            return
        if self.thrown_ball_id is None:
            if not beater.has_ball:
                self.end(MoveStatus.FAILURE, "lost_dodgeball")
            elif self.own_loaded_count(state, self.roster.beater_ids) == 2:
                self.end(MoveStatus.ABORTED, "two_dodgeballs")
            return
        if self.rebound_start is None:
            if not self.logic.process_action_logic.is_charging_throw(beater.id) and beater.has_ball == self.thrown_ball_id:
                self.thrown_ball_id = None # charge dropped without a throw: hold on
            return
        if beater.has_ball:
            self.end(MoveStatus.SUCCESS, "claimed" if self.thrown_ball_id != beater.has_ball else "rebound_recovered")
            return
        thrown_ball = state.balls[self.thrown_ball_id]
        holder = state.players[thrown_ball.holder_id] if thrown_ball.holder_id is not None else None
        if holder is not None and holder.team == self.team:
            self.end(MoveStatus.SUCCESS, "rebound_teammate")
        elif holder is not None and state.third_dodgeball_team != self.team:
            self.end(MoveStatus.FAILURE, "rebound_lost")
        elif ctx.game_time - self.rebound_start > self.rebound_duration:
            self.end(MoveStatus.FAILURE, "rebound_timeout")
        elif self._teammate_first(ctx):
            self.end(MoveStatus.SUCCESS, "left_to_teammate")

    def step(self, ctx: StepContext) -> None:
        """Hold the backup spot and cherry-pick, then win the dodgeball back."""
        state = self.logic.state
        beater = state.players[self.beater_id]
        process_action_logic = self.logic.process_action_logic
        if self.thrown_ball_id is not None:
            if self.rebound_start is None:
                if state.balls[self.thrown_ball_id].holder_id is not None:
                    return # charging: the aim and input are fixed
                self.rebound_start = ctx.game_time
            if state.third_dodgeball_team == self.team:
                process_action_logic.process_claiming(beater.id) # no-op if already claiming; the claim steers to it
                if beater.is_claiming:
                    return
            dodgeball = self.chased_dodgeball()
            if dodgeball is not None:
                self.chase_free_dodgeball(beater, dodgeball)
            else:
                self.default_beater_move(ctx, beater)
            return
        if process_action_logic.is_charging_throw(beater.id):
            return
        best = self.target(beater)
        if best is not None:
            squared_distance, target = best
            if squared_distance <= self.squared_cherry_pick_distance:
                ball_id = beater.has_ball
                if self.throw_decider.throw_at(process_action_logic, beater, target):
                    self.thrown_ball_id = ball_id
                    self.logger.info("Cherry pick by beater %s on %s %s (claim tactic)", beater.id, target.role.value, target.id)
                    return
            elif self.in_band(beater.position):
                self.chase_player(beater, target)
                return
        self.steer_to(beater, self.backup_spot(ctx), self.opponent_beaters(loaded=False), self.evade_unloaded_beater_weight)
