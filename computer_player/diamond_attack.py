"""
Base attack: formation, passing and shooting of the chasers/keeper (DiamondAttackChaserKeeper) and the
pressure of the beaters (DiamondAttackBeater). The attack moves reuse their positioning.
"""
import itertools
import math
import logging
from typing import Dict, Optional, List, Tuple

from computer_player.base_strategy import BaseStrategy, StepContext, TeamRoster
from computer_player.computer_player_utility.move_around_hoop_blockage import MoveAroundHoopBlockage
from computer_player.computer_player_utility.computer_player_utility import BeaterThrowDecider, MoveUtility, PassEvaluator, ScoreAttempter
from core.entities import Player, PlayerRole, Vector2, VolleyBall
from core.game_logic.game_logic import GameLogic
from core.game_logic.process_action_logic import ProcessActionLogic
from core.game_logic.utility_logic import UtilityLogic
from computer_player.computer_player_utility.interception_calculator import InterceptionCalculator
from computer_player.skill import DEFAULT_SKILLS, TeamSkill


class DiamondAttackChaserKeeper(BaseStrategy):
    """
    Chaser/keeper part of the diamond attack formation.

    Players are motivated to form a square around opponent hoops,
    with two players on the sides, one in front, and one behind.

    This is achieved via a move vector towards the hoops and evade vectors to evade:
        - opponent loaded beaters
        - opponent chasers/keeper
        - own chasers/keeper (to keep distance and form square)
    and a quadratic anti evade (pull) vector towards own chasers/keeper, negligible up close
    but outweighing the teammate evasion beyond the max passing distance. With
    `chaser_pull_closest_teammates`, only the closest that many teammates not knocked out pull.

    The volleyball holder shoots if there is a scoring opportunity (ScoreAttempter). Otherwise it passes to a
    teammate that is closer to the hoops or under less pressure, if the pass is safe (`player_passing`).
    With the ActionEvaluator's decision_model 'value', the ActionEvaluator decides between shot, pass and holding instead.

    Getting open (`get_open_weight`): while a teammate holds the volleyball, each off-ball player
    rates its position and eight points `get_open_radius` around it by the clearance of the passing
    lane from the holder (smallest distance of an opponent chaser/keeper to the lane, capped at
    `get_open_clearance_cap`; points beyond the passing distance are skipped, closeness to the
    opponent hoops breaks ties) and is pulled towards the best one with `get_open_weight`.

    Supporting a tackled carrier (`tackle_support_players`): while the own carrier is tackled (within
    `tackle_support_window` game seconds of a tackle), that many of the closest off-ball teammates within
    `tackle_support_max_distance` move to support spots `tackle_support_distance` around the carrier.
    Each spot is rated by the time margin of a pass there (game seconds the fastest opponent chaser/keeper
    in front of the carrier needs longer to reach the passing lane than the volleyball, capped at
    `tackle_support_margin_cap`, constant speeds) minus `tackle_support_travel_weight` times the
    teammate's running time to it. Spots outside the pitch, in the own hoop blockage zones, with a pass
    through the own hoops, or closer than `tackle_support_spacing` to another supporter's spot are skipped.
    Teams without anticipation (skill level) do not support.

    Hoop assignment and evade vectors are computed for all attacking chasers/keepers
    and cached for the step, so moves can position their players the same way
    via `position_player`.
    """

    def __init__(self,
                logic: GameLogic,
                move_around_hoop_blockages: Dict[int, MoveAroundHoopBlockage], # per team, around the team's own hoops
                score_attempter: ScoreAttempter,
                pass_evaluator: PassEvaluator,
                chaser_evade_beater_weight: float = 12, # opponent evade vectors have magnitude weight / distance^2
                chaser_evade_chaser_keeper_weight: float = 4,
                chaser_evade_opponent_max_magnitude: Optional[float] = 2, # cap of each opponent's evade vector after the weight, None: no cap
                chaser_evade_teamate_chaser_keeper_weight: float = 1,
                chaser_pull_teammate_chaser_keeper_distance: Optional[float] = None, # distance at which the quadratic pull to a teammate cancels the teammate evasion, default max passing distance
                volleyball_holder_evade_own_hoop_weight: float|Tuple[float, float] = (1, 2), # one weight, or one each for x and y
                positioning_boundary_buffer_distance: float = 2, # distance from boundary at which to start evading boundary
                passing_threshold: float = 0.8, # minimum interception score (chance of not being intercepted) to attempt a pass ('beam' model of the PassEvaluator only)
                passing_squared_max_distance: float = 400, # m^2, volleyball to receiver
                get_open_weight: Optional[float] = None, # None: no getting open
                get_open_radius: float = 2.0, # m
                get_open_clearance_cap: float = 3.0, # m, more lane clearance does not count
                chaser_pull_closest_teammates: Optional[int] = None, # None: every teammate not knocked out pulls
                tackle_support_players: Optional[int] = None, # None: no support for a tackled carrier
                tackle_support_window: float = 1.0, # game seconds after a tackle
                tackle_support_distance: float = 4.0, # m from the carrier
                tackle_support_max_distance: float = 12.0, # m, only teammates this close to the carrier support
                tackle_support_directions: int = 12, # candidate spots around the carrier
                tackle_support_margin_cap: float = 1.0, # game seconds
                tackle_support_travel_weight: float = 0.3, # rating per game second of running to the spot
                tackle_support_spacing: float = 2.0, # m between the spots of two supporters
                skills: Optional[Dict[int, TeamSkill]] = None, # per team; None: no handicap
                logger: Optional[logging.Logger] = None
                ):
        """Configure attack-team positioning, passing, and scoring heuristics."""
        super().__init__(logic, logger)
        self.skills = skills or DEFAULT_SKILLS
        self.move_around_hoop_blockages = move_around_hoop_blockages
        self.score_attempter = score_attempter
        self.pass_evaluator = pass_evaluator
        self.action_evaluator = None # optional ActionEvaluator, set by the orchestrator; with decision_model 'value' it replaces shoot-then-pass
        self.chaser_evade_beater_weight = chaser_evade_beater_weight
        self.chaser_evade_chaser_keeper_weight = chaser_evade_chaser_keeper_weight
        self.chaser_evade_opponent_max_magnitude = chaser_evade_opponent_max_magnitude
        self.chaser_evade_teamate_chaser_keeper_weight = chaser_evade_teamate_chaser_keeper_weight
        self.volleyball_holder_evade_own_hoop_weight = volleyball_holder_evade_own_hoop_weight
        self.positioning_boundary_buffer_distance = positioning_boundary_buffer_distance
        self.passing_threshold = passing_threshold
        self.passing_squared_max_distance = passing_squared_max_distance
        if chaser_pull_teammate_chaser_keeper_distance is None:
            chaser_pull_teammate_chaser_keeper_distance = passing_squared_max_distance ** 0.5
        # pull weight * d^2 equals evade weight / d at the pull distance: push dominates below it, pull above it
        self.chaser_pull_teammate_chaser_keeper_weight = chaser_evade_teamate_chaser_keeper_weight / chaser_pull_teammate_chaser_keeper_distance ** 3
        self.get_open_weight = get_open_weight
        self.get_open_radius = get_open_radius
        self.get_open_clearance_cap = get_open_clearance_cap
        self._get_open_offsets = [(0.0, 0.0)] + [
            (get_open_radius * math.cos(i * math.pi / 4), get_open_radius * math.sin(i * math.pi / 4)) for i in range(8)
        ]
        self.chaser_pull_closest_teammates = chaser_pull_closest_teammates
        self.tackle_support_players = tackle_support_players
        self.tackle_support_window = tackle_support_window
        self.squared_tackle_support_max_distance = tackle_support_max_distance ** 2
        self.tackle_support_margin_cap = tackle_support_margin_cap
        self.tackle_support_travel_weight = tackle_support_travel_weight
        self.squared_tackle_support_spacing = tackle_support_spacing ** 2
        self._tackle_support_offsets = [
            (tackle_support_distance * math.cos(2 * math.pi * i / tackle_support_directions),
             tackle_support_distance * math.sin(2 * math.pi * i / tackle_support_directions))
            for i in range(tackle_support_directions)
        ]
        # cached per step by __call__
        self.roster: Optional[TeamRoster] = None
        self.move_vectors: Dict[str, Vector2] = {}
        self.evade_vectors: Dict[str, Vector2] = {}
        self.dt: float = 0.0

    def move_to_volleyball(self,
                           volleyball: VolleyBall,
                           next_volleyball_holder_id: str,
                           intercepting_position: Optional[Vector2] = None
                           ):
            """Direct the predicted next holder toward the ball or intercept point."""
            next_holder = self.logic.state.players[next_volleyball_holder_id]
            if intercepting_position is not None:
                next_holder.direction = Vector2(
                    intercepting_position.x - next_holder.position.x,
                    intercepting_position.y - next_holder.position.y
                )
            else:
                next_holder.direction = Vector2(
                    volleyball.position.x - next_holder.position.x,
                    volleyball.position.y - next_holder.position.y
                )

    def chaser_keeper_positioning(self, player: Player, total_evade_vector: Vector2, move_vector: Optional[Vector2] = None):
        """
        Blend formation movement with evade vectors and boundary protection and set the player's direction.

        `move_vector` is the pull to the player's hoop (None: straight towards the opponent's end); it is changed in place.
        Added to it are:
            - `total_evade_vector` (evade_vectors_chaser_keeper_calculation): opponent loaded beaters, opponent
              chasers/keeper, own chasers/keeper (to keep distance and form square, pulled back when far away)
            - the get-open pull without the volleyball (`get_open_weight`)
            - own hoops when carrying the volleyball (to avoid running through own hoops)
        Chasers go around the own hoop blockage zones.
        """
        team = self.roster.team
        if move_vector is None:
            move_vector = Vector2(
                1 - 2 * team, # 1 for team 0 attacking, -1 for team 1 attacking
                0
            )
        move_vector.x += total_evade_vector.x
        move_vector.y += total_evade_vector.y
        if not player.has_ball and self.get_open_weight is not None:
            get_open_vector = self.get_open_vector(player)
            move_vector.x += get_open_vector.x
            move_vector.y += get_open_vector.y
        if player.has_ball:
            for hoop in self.roster.own_hoops:
                evade_vector = MoveUtility.evade(player.position, hoop.position, weight=self.volleyball_holder_evade_own_hoop_weight)
                move_vector.x += evade_vector.x
                move_vector.y += evade_vector.y
        move_vector = MoveUtility.adjust_move_vector_to_avoid_boundary(
            player.position,
            move_vector,
            boundary_x_min = self.logic.state.boundaries_x[0],
            boundary_x_max = self.logic.state.boundaries_x[1],
            boundary_y_min = self.logic.state.boundaries_y[0],
            boundary_y_max = self.logic.state.boundaries_y[1],
            buffer = self.positioning_boundary_buffer_distance
        )
        if player.role == PlayerRole.CHASER:
            # the evade and get-open pulls can point into the own hoop blockage, check the way until the next step
            move_vector = self.move_around_hoop_blockages[team].avoid(player, move_vector, lookahead_distance=player.max_speed * self.dt)
        player.direction = Vector2(move_vector.x, move_vector.y)

    def get_open_vector(self, player: Player) -> Vector2:
        """Pull of weight `get_open_weight` towards the point around `player` with the clearest passing lane from the teammate holder."""
        state = self.logic.state
        holder_id = state.volleyball.holder_id
        holder = state.players.get(holder_id) if holder_id is not None else None
        if holder is None or holder.team != player.team or holder.id == player.id:
            return Vector2(0, 0)
        defenders = [state.players[player_id] for player_id in self.roster.opponent_chaser_keeper_ids if not state.players[player_id].is_knocked_out]
        hx, hy = holder.position.x, holder.position.y
        best_score, best_offset = None, (0.0, 0.0)
        for ox, oy in self._get_open_offsets:
            px, py = player.position.x + ox, player.position.y + oy
            lane_x, lane_y = px - hx, py - hy
            squared_lane_length = lane_x ** 2 + lane_y ** 2
            if squared_lane_length > self.passing_squared_max_distance:
                continue
            clearance = self.get_open_clearance_cap
            for defender in defenders:
                # distance of the defender to the lane segment holder -> point
                if squared_lane_length == 0:
                    fraction = 0.0
                else:
                    fraction = min(1.0, max(0.0, ((defender.position.x - hx) * lane_x + (defender.position.y - hy) * lane_y) / squared_lane_length))
                distance = math.hypot(defender.position.x - hx - fraction * lane_x, defender.position.y - hy - fraction * lane_y)
                clearance = min(clearance, distance)
            hoop_distance = min(math.hypot(px - hoop.position.x, py - hoop.position.y) for hoop in self.roster.opponent_hoops)
            score = clearance - 0.01 * hoop_distance
            if best_score is None or score > best_score:
                best_score, best_offset = score, (ox, oy)
        magnitude = math.hypot(*best_offset)
        if magnitude == 0:
            return Vector2(0, 0)
        return Vector2(best_offset[0] / magnitude * self.get_open_weight, best_offset[1] / magnitude * self.get_open_weight)

    def support_tackled_carrier(self, player: Player, spot: Vector2):
        """Run to the support spot of a tackled carrier, around the own hoops if needed."""
        if player.role == PlayerRole.CHASER:
            player.direction = self.move_around_hoop_blockages[self.roster.team](player, spot)
        else:
            player.direction = Vector2(spot.x - player.position.x, spot.y - player.position.y)

    def position_player(self, player: Player):
        """Position one attacking chaser/keeper with the move and evade vectors cached in this step."""
        self.chaser_keeper_positioning(player, self.evade_vectors.get(player.id, Vector2(0, 0)), self.move_vectors.get(player.id, None))

    def move_chaser_keeper_hoops(self, players: List[Player]) -> Dict[str, Vector2]:
        """
        Assign attacking chasers/keepers to attack hoops (the centre hoop twice) with the smallest sum of squared distances.
        Solving an Assignment Problem but since there are so few players and hoops we can just do it with a brute force approach.
        Returns the unit vector towards the assigned hoop per player id, for chasers around the own hoops if they are in the way.
        """
        move_vectors_dict = {}
        player_positions = [player.position for player in players]
        attack_hoops = self.roster.opponent_hoops
        hoops = attack_hoops + [attack_hoops[1]] # add center hoop as additional "hoop"
        target_positions = [hoop.position for hoop in hoops]
        best_permutation, _ = self.solve_assignment_problem(player_positions, target_positions)
        max_player_index = len(player_positions) - 1
        move_around_hoop_blockage = self.move_around_hoop_blockages[self.roster.team]
        for i, player_index in enumerate(best_permutation):
            if player_index > max_player_index:
                continue
            player = players[player_index]
            hoop = hoops[i]
            if player.role == PlayerRole.CHASER:
                move_vector = move_around_hoop_blockage(player, hoop.position)
            else:
                move_vector = Vector2(
                    hoop.position.x - player.position.x,
                    hoop.position.y - player.position.y
                )
            move_vector_mag = UtilityLogic._magnitude(move_vector)
            if move_vector_mag == 0:
                move_vector = Vector2(0, 0)
            else:
                move_vector = Vector2(
                    move_vector.x / move_vector_mag,
                    move_vector.y / move_vector_mag
                )
            move_vectors_dict[player.id] = move_vector
        return move_vectors_dict

    def evade_vectors_chaser_keeper_calculation(self, roster: Optional[TeamRoster] = None) -> Dict[str, Vector2]:
        """
        Sum of evade vectors per attacking chaser/keeper (of `roster`, default the current step's): away from loaded
        opponent beaters, opponent chasers/keepers and own chasers/keepers, plus the quadratic pull to the teammates.
        """
        roster = roster or self.roster
        evade_vectors_dict = {}
        team = roster.team
        on_pitch_teammates = [self.logic.state.players[player_id] for player_id in roster.chaser_keeper_ids
                              if not self.logic.state.players[player_id].is_knocked_out]
        for player_id in roster.chaser_keeper_ids:
            player = self.logic.state.players[player_id]
            total_evade_vector = Vector2(0, 0)
            pulling_ids = None # None: all teammates not knocked out
            if self.chaser_pull_closest_teammates is not None:
                others = sorted((other for other in on_pitch_teammates if other.id != player_id),
                                key=lambda other: UtilityLogic._squared_distance(player.position, other.position))
                pulling_ids = {other.id for other in others[:self.chaser_pull_closest_teammates]}
            for other_player in self.logic.state.players.values():
                if other_player.team != team:
                    if other_player.role == PlayerRole.BEATER and other_player.has_ball:
                        evade_vector = MoveUtility.evade_squared(player.position, other_player.position, weight=self.chaser_evade_beater_weight, max_magnitude=self.chaser_evade_opponent_max_magnitude)
                        total_evade_vector.x += evade_vector.x
                        total_evade_vector.y += evade_vector.y
                    elif other_player.role in [PlayerRole.CHASER, PlayerRole.KEEPER]: # if chaser or keeper, also check distance and evade if too close
                        evade_vector = MoveUtility.evade_squared(player.position, other_player.position, weight=self.chaser_evade_chaser_keeper_weight, max_magnitude=self.chaser_evade_opponent_max_magnitude)
                        total_evade_vector.x += evade_vector.x
                        total_evade_vector.y += evade_vector.y
                elif other_player.role in [PlayerRole.CHASER, PlayerRole.KEEPER] and other_player.id != player.id: # also evade teammates who are chasers or keepers to avoid clustering
                    evade_vector = MoveUtility.evade(player.position, other_player.position, weight=self.chaser_evade_teamate_chaser_keeper_weight)
                    total_evade_vector.x += evade_vector.x
                    total_evade_vector.y += evade_vector.y
                    if not other_player.is_knocked_out and (pulling_ids is None or other_player.id in pulling_ids): # anti evade: keep teammates within passing distance
                        pull_vector = MoveUtility.attract_quadratic(player.position, other_player.position, weight=self.chaser_pull_teammate_chaser_keeper_weight)
                        total_evade_vector.x += pull_vector.x
                        total_evade_vector.y += pull_vector.y
            evade_vectors_dict[player.id] = total_evade_vector
        return evade_vectors_dict

    def tackle_support_targets(self, holder: Player, candidate_ids: List[str]) -> Dict[str, Vector2]:
        """Support spot per supporting teammate of the tackled `holder`, see the class docstring."""
        state = self.logic.state
        volleyball = state.volleyball
        supporters = []
        for player_id in candidate_ids:
            player = state.players[player_id]
            if player.id == holder.id or player.role not in (PlayerRole.CHASER, PlayerRole.KEEPER):
                continue
            if player.is_knocked_out or player.inbounding:
                continue
            squared_distance = UtilityLogic._squared_distance(player.position, holder.position)
            if squared_distance <= self.squared_tackle_support_max_distance:
                supporters.append((squared_distance, player))
        if not supporters:
            return {}
        supporters.sort(key=lambda item: item[0])
        defenders = [state.players[player_id] for player_id in self.roster.opponent_chaser_keeper_ids if not state.players[player_id].is_knocked_out]
        throw_speed = ProcessActionLogic.effective_throw_velocity(holder)
        if throw_speed <= 0:
            return {}
        x_min, x_max = state.boundaries_x[0] + 1, state.boundaries_x[1] - 1
        y_min, y_max = state.boundaries_y[0] + 1, state.boundaries_y[1] - 1
        ball_x, ball_y = volleyball.position.x, volleyball.position.y
        spots = [] # (pass time margin, spot)
        for ox, oy in self._tackle_support_offsets:
            x, y = holder.position.x + ox, holder.position.y + oy
            if not (x_min <= x <= x_max and y_min <= y <= y_max):
                continue
            if any(abs(x - hoop.position.x) < 1.0 and abs(y - hoop.position.y) < hoop.radius + 0.6 for hoop in self.roster.own_hoops):
                continue # in (or right at) an own hoop blockage zone
            lane_x, lane_y = x - ball_x, y - ball_y
            lane_length = math.hypot(lane_x, lane_y)
            if lane_length == 0:
                continue
            if InterceptionCalculator.throw_through_hoop(volleyball, Vector2(lane_x / lane_length * throw_speed, lane_y / lane_length * throw_speed), self.roster.own_hoops):
                continue
            ux, uy = lane_x / lane_length, lane_y / lane_length
            margin = self.tackle_support_margin_cap
            for defender in defenders:
                along = (defender.position.x - ball_x) * ux + (defender.position.y - ball_y) * uy
                if along <= 0:
                    continue # behind the carrier, cannot get in front of the pass
                along = min(along, lane_length)
                reach = defender.radius + volleyball.radius
                distance = math.hypot(defender.position.x - ball_x - along * ux, defender.position.y - ball_y - along * uy)
                defender_time = max(0.0, distance - reach) / defender.max_speed if defender.max_speed > 0 else float('inf')
                margin = min(margin, defender_time - along / throw_speed)
            spots.append((margin, Vector2(x, y)))
        targets = {}
        for _, player in supporters[:self.tackle_support_players]:
            best_score, best_spot = None, None
            for margin, spot in spots:
                if any(UtilityLogic._squared_distance(spot, taken) < self.squared_tackle_support_spacing for taken in targets.values()):
                    continue
                travel_time = math.hypot(spot.x - player.position.x, spot.y - player.position.y) / player.max_speed if player.max_speed > 0 else 0.0
                score = margin - self.tackle_support_travel_weight * travel_time
                if best_score is None or score > best_score:
                    best_score, best_spot = score, spot
            if best_spot is not None:
                targets[player.id] = best_spot
        return targets

    def position_penalty(self, player: Player) -> float:
        """Pass-to-player score of an attacking chaser/keeper in this step, the lower the better."""
        return self.pass_evaluator.position_penalty(player, self.roster.opponent_hoops, self.evade_vectors.get(player.id, Vector2(0, 0)))

    def player_passing(self, volleyball: VolleyBall, volleyball_holder: Player):
        """
         For each chaser/keeper of the team (the holder included), which is:
            - not knocked out
            - within passing distance of the volleyball

         calculate position penalty (PassEvaluator.position_penalty, with the decision noise of the team's skill level) based on:
            - their squared distance to the closest attack hoop (the closer the better, since they can receive the ball and have a better chance to score or draw opponents when closer to the hoops)
            - their total_evade_vector magnitude (the higher the more pressure on that player, so the less likely we want to pass to them)

        Go through them by lowest position penalty and pass to the first one that the ball reaches, not through the own hoops, and whose pass
        is safe (PassEvaluator.is_safe: time margin or beam interception model), once it has been the choice for the team's reaction time.
        Teammates with a higher penalty than the volleyball_holder are not considered, the holder keeps the ball instead.
        """
        if volleyball.is_dead:
            return # don't pass if ball is dead, just try to get it back to life
        skill = self.skills[volleyball_holder.team]
        position_penalty_dict = {}
        for player_id in self.roster.chaser_keeper_ids:
            player = self.logic.state.players[player_id]
            if player.is_knocked_out:
                continue
            if self.logic.state.squared_distances_ball_player_dicts[volleyball.id][player_id] > self.passing_squared_max_distance:
                continue
            position_penalty_dict[player.id] = self.position_penalty(player)
            # as the team judges it (decision noise, relative as the penalty is a squared distance)
            noise = skill.noise('pass_position_penalty', player.id)
            if noise:
                position_penalty_dict[player.id] *= math.exp(noise)
        sorted_position_penalty = sorted(position_penalty_dict.items(), key=lambda x: x[1])

        # loop through sorted position penalty and pass to the first teammate that has a good enough interception score, if there is no such teammate then keep the ball
        for best_player_id, best_position_penalty in sorted_position_penalty:
            if best_player_id == volleyball_holder.id:
                self.logger.debug("Best player to pass to is current holder %s with position penalty %s, so keeping the ball", best_player_id, best_position_penalty)
                return
            best_player = self.logic.state.players[best_player_id]
            pass_option = self.pass_evaluator.evaluate(volleyball, volleyball_holder, best_player, self.roster.own_hoops, self.roster.opponent_chaser_keeper_ids)
            if pass_option is None:
                continue # unreachable or through own hoops, look for next best player
            if self.pass_evaluator.is_safe(pass_option, self.passing_threshold, strict=True):
                # the pass is played once it has been the choice for the team's reaction time; until then the holder keeps the ball
                if skill.reacted('pass', (volleyball_holder.id, best_player_id), True):
                    if self.pass_evaluator.throw(self.logic.process_action_logic, volleyball_holder, pass_option):
                        self.logger.info("Passing from player %s to player %s with position penalty %s and interception score %s", volleyball_holder.id, best_player_id, best_position_penalty, pass_option.interception_score)
                return

    def solve_assignment_problem(self, player_positions: List[Vector2], target_positions: List[Vector2]):
        """
        Minimum-cost assignment using squared-distance cost, by trying all permutations.

        Returns (player index per target position, cost in m^2). An index beyond the last player means that
        the target stays free. Expects at most as many players as targets. ([], inf) without players or targets.
        """
        if len(player_positions) == 0 or len(target_positions) == 0:
            return [], float('inf')
        best_cost = float('inf')
        best_perm = None
        max_player_index = len(player_positions) - 1
        for perm in itertools.permutations(range(len(target_positions))):
            cost = 0
            for i, player_index in enumerate(perm):
                if player_index > max_player_index: # if there are more target positions than players, some target positions will not be assigned a player
                    continue
                cost += UtilityLogic._squared_distance(player_positions[player_index], target_positions[i])
            if cost < best_cost:
                best_cost = cost
                best_perm = perm
        return list(best_perm), float(best_cost)

    def __call__(self,
                 ctx: StepContext,
                 team: int,
                 controlled_ids: List[str],
                 assigned_beater_ids: List[str]):
        """
        Execute one diamond-attack step for the attacking chasers/keepers in `controlled_ids`: the holder is positioned
        and shoots or passes, the expected next holder of a loose volleyball runs to it, the others support or position.
        """
        self.roster = ctx.rosters[team]
        self.dt = ctx.dt
        volleyball = self.logic.state.volleyball
        not_knocked_out_chaser_keeper = [
            player for player in (self.logic.state.players[player_id] for player_id in self.roster.chaser_keeper_ids)
            if not player.is_knocked_out
        ]
        self.move_vectors = self.move_chaser_keeper_hoops(not_knocked_out_chaser_keeper)
        self.evade_vectors = self.evade_vectors_chaser_keeper_calculation()

        next_volleyball_holder_id = ctx.possession.player_id
        controlled_id_set = set(controlled_ids)
        support_targets = {}
        if (self.tackle_support_players is not None and ctx.anticipates(team) # skill level
                and volleyball.holder_id is not None and volleyball.time_since_carrier_tackled <= self.tackle_support_window):
            holder = self.logic.state.players[volleyball.holder_id]
            if holder.team == team:
                support_targets = self.tackle_support_targets(holder, controlled_ids)
        if next_volleyball_holder_id in controlled_id_set:
            if volleyball.holder_id is None:
                self.move_to_volleyball(volleyball, next_volleyball_holder_id, ctx.possession.intercepting_position)
            else: # already hold of volleyball
                volleyball_holder = self.logic.state.players[volleyball.holder_id]
                self.position_player(volleyball_holder) # position volleyball holder to evade opponents while holding the ball
                if self.logic.process_action_logic.is_charging_throw(volleyball_holder.id):
                    pass # winding up a shot or pass already
                elif self.action_evaluator is not None and self.action_evaluator.enabled:
                    if not volleyball.is_dead:
                        self.action_evaluator.decide_and_act(volleyball, volleyball_holder, self.roster)
                else:
                    tries_to_score = self.score_attempter.attempt(volleyball, volleyball_holder, self.roster.opponent_hoops, self.roster.opponent_chaser_keeper_ids)
                    if not tries_to_score:
                        self.player_passing(volleyball=volleyball, volleyball_holder=volleyball_holder)
        for player_id in controlled_ids:
            if player_id != next_volleyball_holder_id: # dealing with volleyball holder before
                player = self.logic.state.players[player_id]
                if player.role in [PlayerRole.CHASER, PlayerRole.KEEPER]:
                    # not if knocked out, inbounding, or if keeper and volleyball is dead and in their possession (since in that case they should be trying to get the ball back to life instead of positioning for attack)
                    if not player.is_knocked_out and not player.inbounding and not (player.role == PlayerRole.KEEPER and volleyball.is_dead and volleyball.possession_team == player.team):
                        if player_id in support_targets:
                            self.support_tackled_carrier(player, support_targets[player_id])
                        else:
                            self.position_player(player)


class DiamondAttackBeater(BaseStrategy):
    """
    Beater part of the attack: making pressure similar to getting bludger control / ready go.

    Beaters move to the volleyball (with `anticipate_volleyball` during a pass to where it will be caught).
    They are drawn to loaded opponent beaters (negative evade weights), and loaded ones evade unloaded
    opponent beaters. Loaded beaters throw at loaded opponent beaters in range, otherwise they look for a
    cherry pick (CherryPicker).

    Protecting the carrier (`protect_carrier_distance`): a loaded beater beats the opponent
    chaser/keeper closest to the own volleyball holder if it is within that distance of the holder
    (tackling or about to) and within `protect_carrier_throw_distance` of the beater. The CherryPicker
    has its own option of the same name, which follows such an opponent as well.
    """
    def __init__(self,
                 logic: GameLogic,
                 beater_throw_decider: BeaterThrowDecider,
                 unloaded_beater_evade_loaded_opponent_beater_weight: float = -3, # negative: an unloaded beater is drawn to loaded opponent beaters to try to get the ball from them
                 loaded_beater_evade_loaded_opponent_beater_weight: float = -2, # negative: a loaded beater is drawn to loaded opponent beaters as well
                 loaded_beater_evade_unloaded_opponent_beater_weight: float = 2, # positive: a loaded beater keeps away from unloaded opponent beaters
                 protect_carrier_distance: Optional[float] = None, # m; None: no protection beats
                 protect_carrier_throw_distance: float = 5.0, # m
                 anticipate_volleyball: bool = False,
                 logger: Optional[logging.Logger] = None
                 ):
        """Configure beater pressure weights."""
        super().__init__(logic, logger)
        self.beater_throw_decider = beater_throw_decider
        self.squared_protect_carrier_distance = protect_carrier_distance**2 if protect_carrier_distance is not None else None
        self.squared_protect_carrier_throw_distance = protect_carrier_throw_distance**2
        self.cherry_picker = None # optional CherryPicker, set by the orchestrator
        self.unloaded_beater_evade_loaded_opponent_beater_weight = unloaded_beater_evade_loaded_opponent_beater_weight
        self.loaded_beater_evade_loaded_opponent_beater_weight = loaded_beater_evade_loaded_opponent_beater_weight
        self.loaded_beater_evade_unloaded_opponent_beater_weight = loaded_beater_evade_unloaded_opponent_beater_weight
        self.anticipate_volleyball = anticipate_volleyball

    def beater_move_action(self, beater: Player, volleyball_position: Vector2, opponent_beater_ids: List[str]):
        """
        Move to volleyball.

        If loaded, evade unloaded opponent beaters.

        Anti-evade towards loaded opponent beaters, the closer the more aggressive towards them.

        Different weights depending on if our beater is loaded.
        """
        move_vector = Vector2(
            volleyball_position.x - beater.position.x,
            volleyball_position.y - beater.position.y
        )
        evade_vectors = []
        if beater.has_ball:
            weight_loaded_opponent_beater = self.loaded_beater_evade_loaded_opponent_beater_weight
        else:
            weight_loaded_opponent_beater = self.unloaded_beater_evade_loaded_opponent_beater_weight
        for opponent_beater_id in opponent_beater_ids:
            opponent_beater = self.logic.state.players[opponent_beater_id]
            if opponent_beater.is_knocked_out:
                continue
            if opponent_beater.has_ball:
                evade_vector = MoveUtility.evade(beater.position, opponent_beater.position, weight=weight_loaded_opponent_beater)
            elif beater.has_ball:
                evade_vector = MoveUtility.evade(beater.position, opponent_beater.position, weight=self.loaded_beater_evade_unloaded_opponent_beater_weight)
            else: # unloaded opponent only matters if beater has ball
                continue
            evade_vectors.append(evade_vector)
        for evade_vector in evade_vectors:
            move_vector.x += evade_vector.x
            move_vector.y += evade_vector.y
        beater.direction = move_vector

    def beater_throw_action(self, beater: Player, roster: TeamRoster):
        """Throw at a loaded opposing beater when the throw policy allows it, otherwise protect the carrier, otherwise look for a cherry pick."""
        if not beater.has_ball:
            return
        for opponent_beater_id in roster.opponent_beater_ids:
            opponent_beater = self.logic.state.players[opponent_beater_id]
            if opponent_beater.is_knocked_out:
                continue
            if opponent_beater.has_ball:
                if self.beater_throw_decider.should_throw_at_loaded_beater(beater, opponent_beater):
                    # throw at first egligble loaded opponent beater
                    if self.beater_throw_decider.throw_at(self.logic.process_action_logic, beater, opponent_beater):
                        return
                    break
        if self.protect_carrier(beater, roster):
            return
        if self.cherry_picker is not None:
            self.cherry_picker.try_pick(beater, roster, on_attack=True)

    def protect_carrier(self, beater: Player, roster: TeamRoster) -> bool:
        """Beat the opponent chaser/keeper closest to the own volleyball holder if it threatens it. Returns whether it threw."""
        if self.squared_protect_carrier_distance is None:
            return False
        state = self.logic.state
        holder = state.players.get(state.volleyball.holder_id) if state.volleyball.holder_id is not None else None
        if holder is None or holder.team != roster.team:
            return False
        best_target, best_squared_distance = None, self.squared_protect_carrier_distance
        for opponent_id in roster.opponent_chaser_keeper_ids:
            opponent = state.players[opponent_id]
            if opponent.is_knocked_out or opponent.dodgeball_immunity or opponent.id in self.beater_throw_decider.pending_throws:
                continue
            squared_distance = UtilityLogic._squared_distance(opponent.position, holder.position)
            if squared_distance > best_squared_distance:
                continue
            if UtilityLogic._squared_distance(beater.position, opponent.position) > self.squared_protect_carrier_throw_distance:
                continue
            best_target, best_squared_distance = opponent, squared_distance
        if best_target is None:
            return False
        if self.beater_throw_decider.throw_at(self.logic.process_action_logic, beater, best_target):
            self.logger.info("Beater %s protects carrier %s by beating %s", beater.id, holder.id, best_target.id)
            return True
        return False

    def __call__(self,
                 ctx: StepContext,
                 team: int,
                 controlled_ids: List[str],
                 assigned_beater_ids: List[str]):
        """Move and throw for the attacking beaters in `controlled_ids` not fetching a dodgeball."""
        volleyball_position = self.logic.state.volleyball.position
        if self.anticipate_volleyball and ctx.anticipates(team) and ctx.anticipated_volleyball_position is not None:
            volleyball_position = ctx.anticipated_volleyball_position
        roster = ctx.rosters[team]
        for player_id in controlled_ids:
            player = self.logic.state.players[player_id]
            if player.role == PlayerRole.BEATER and player.id not in assigned_beater_ids:
                self.beater_move_action(player, volleyball_position, roster.opponent_beater_ids)
                self.beater_throw_action(player, roster)
