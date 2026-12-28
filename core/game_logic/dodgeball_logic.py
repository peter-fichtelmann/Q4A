"""Dodgeball rules of GameLogic: pickups, beats, catches and the third dodgeball."""
import logging
import math
import random
from core.game_state import GameState
from core.game_logic.penalty_logic import THIRD_DODGEBALL
from core.entities import Player, Ball, VolleyBall, DodgeBall, Vector2, PlayerRole, BallType
from core.game_logic.process_action_logic import ProcessActionLogic

BASE_LOGGER = logging.getLogger('quadball.game_logic')

class DodgeballLogic:
    """
    Handles dodgeball pickups, beats, and third-dodgeball enforcement.

    Attributes:
        state: Shared GameState instance for entities and rules.
        penalty_logic: Optional PenaltyLogic for third-dodgeball penalties.
    """

    def __init__(self, game_state: GameState, penalty_logic=None, logger: logging.Logger | None = None):
        """
        Initialize dodgeball rule handling.

        Args:
            game_state: The active GameState instance.
            penalty_logic: PenaltyLogic for third-dodgeball interferences. Without it (None) an interference raises an error.
            logger: Logger to use. If None, uses BASE_LOGGER.
        """
        self.state = game_state
        self.penalty_logic = penalty_logic
        self.stats = None # MatchStats, see GameLogic.set_stats
        self.logger = logger or BASE_LOGGER

    def _check_dodgeball_possession_of_player(self, player: Player, dodgeball: Ball) -> bool:
        """
        Attempt to assign a dodgeball to a player (beater only).
        
        A player can pick up a dodgeball if:
        - The player is a Beater
        - The player is not currently holding a ball (one per beater)
        - The player's catch cooldown has expired (prevents immediate re-catches after throwing)

        If it is the third dodgeball and the player's team is not the assigned one, the pickup is a third
        dodgeball interference: PenaltyLogic handles it and the player does not get the dodgeball.
        A pickup ends the player's claim, and a turnover of the dodgeball (which then cannot be thrown for a while).

        Args:
            player: The player attempting to pick up the dodgeball
            dodgeball: The dodgeball to pick up

        Returns:
            True if the dodgeball was picked up or the attempt was an interference, False otherwise
        """
        if player.catch_cooldown <= 0.0:
            if player.role == PlayerRole.BEATER:
                if not player.has_ball:
                    if self.state.third_dodgeball == dodgeball.id and self.state.third_dodgeball_team != player.team:
                        # third dodgeball and player in already dodgeball possesing team
                        self.penalty_logic._third_dodgeball_interference(player, dodgeball)
                    else:
                    # Player picks up dodgeball
                        dodgeball.holder_id = player.id
                        dodgeball.possession_team = player.team
                        player.has_ball = dodgeball.id
                        if dodgeball.turnover_to_player is not None:
                            dodgeball.turnover_to_player = None
                            player.is_receiving_turnover_ball = False
                            self.state.block_turnover_throw(player.id)
                        ProcessActionLogic.end_claim(player)
                        if self.stats is not None:
                            self.stats.on_pickup(player, dodgeball)
                        self.logger.info("Player %s picked up dodgeball %s", player.id, dodgeball.id)
                    return True
        return False

    def _check_dodgeball_interactions(self) -> None:
        """
        Check and handle all dodgeball interactions with players.

        For each free dodgeball, processes interactions with the players touching it:
        - Dead dodgeballs (no possession team): Allow pickup by beaters
        - Live dodgeballs (thrown): Allow pickup by beaters of the throwing team, otherwise check for catches
          by opponent beaters without a ball, then for beats
        - Dodgeballs in turnover: Only the designated player interacts

        Collision detection uses precomputed distances sorted nearest-first
        for efficiency. Stops checking a dodgeball once it is picked up or caught; a beat does not
        stop the check, so one throw can beat several players.
        """
        dodgeballs = self.state.dodgeballs
        if len(dodgeballs) == 0:
            return  # No dodgeballs exist
        for dodgeball in dodgeballs:
            if dodgeball.holder_id is not None:
                # a held dodgeball can neither be picked up (a touching teammate would take it without clearing the holder's has_ball) nor beat
                continue
            # Distances are sorted ascending; once above this threshold no player can interact.
            max_interaction_dist_sq = (dodgeball.radius + self.state.max_player_radius) ** 2
            # for other_id, distance in self._get_sorted_distances(dodgeball.id).items():
            for other_id, distance in self.state.squared_distances_ball_player.get(dodgeball.id, []):
                if distance > max_interaction_dist_sq:
                    break
                player = self.state.players.get(other_id)
                if player is None:
                    continue
                if player.role == PlayerRole.SEEKER and not self.state.seeker_on_pitch:
                    continue  # skip seeker-dodgeball interactions when seekers are not on pitch
                if not player.is_knocked_out:
                    if distance < (player.radius + dodgeball.radius) ** 2:
                        if dodgeball.turnover_to_player is not None and dodgeball.turnover_to_player != player.id:
                            continue # dodgeball in turnover can only be picked up by designated player
                        else:
                            # check if loose dead dodgeball or beater of same team
                            if dodgeball.possession_team is None or (
                                dodgeball.possession_team == player.team and player.role == PlayerRole.BEATER
                                ) or (
                                dodgeball.turnover_to_player is not None and dodgeball.possession_team != player.team and player.is_receiving_turnover_ball
                                ): # ball pickup with dead dodgeball or beater own team or ball in turnover to other team
                                if self._check_dodgeball_possession_of_player(player, dodgeball):
                                    break
                            else: # beat checks
                                if self._try_catch(player, dodgeball):
                                    break
                                self._check_beats(player, dodgeball, dodgeballs)
                                # if self._check_beats(player, dodgeball):
                                    # break only one beat allowed?


    def catch_probability(self, player: Player, facing: Vector2, ball_velocity: Vector2, dead_velocity: float) -> float:
        """
        Probability that a beater catches an opponent dodgeball touching them, the product of two parts:
        - Angle between `facing` and the direction the ball comes from: 1 head-on, falling linearly to 0 at
          state.dodgeball_catch_max_angle_deg (from the side or the back)
        - Ball velocity v: ((max - v) / (max - dead_velocity)) ** state.dodgeball_catch_velocity_exponent with
          max = state.dodgeball_catch_max_velocity, so 0 from the max velocity on and 1 for a dodgeball about to be dead

        Args:
            player: The beater; only the team is used, who faces the opponents' half without a `facing`.
            facing: Unit vector the beater faces, (0, 0) if they have not run yet.
            ball_velocity: Velocity of the dodgeball at the contact, in m per game second.
            dead_velocity: Velocity below which the dodgeball is dead.
        """
        max_velocity = self.state.dodgeball_catch_max_velocity
        speed = math.hypot(ball_velocity.x, ball_velocity.y)
        if speed == 0 or speed >= max_velocity or dead_velocity >= max_velocity:
            return 0.0
        facing_x, facing_y = facing.x, facing.y
        if facing_x == 0 and facing_y == 0:
            facing_x = 1.0 if player.team == self.state.team_0 else -1.0
        cos_angle = -(facing_x * ball_velocity.x + facing_y * ball_velocity.y) / speed
        angle = math.degrees(math.acos(max(-1.0, min(1.0, cos_angle))))
        angle_part = max(0.0, 1.0 - angle / self.state.dodgeball_catch_max_angle_deg)
        velocity_part = min(1.0, (max_velocity - speed) / (max_velocity - dead_velocity))
        return angle_part * velocity_part ** self.state.dodgeball_catch_velocity_exponent

    def may_catch(self, player: Player, dodgeball: DodgeBall) -> bool:
        """Whether `player` may catch this live opponent dodgeball at all: a beater without a ball. Ignores the catch cooldown."""
        return (
            player.role == PlayerRole.BEATER
            and not player.has_ball
            and not player.is_knocked_out
            and not player.dodgeball_immunity # it bounces off
            and dodgeball.holder_id is None
            and dodgeball.turnover_to_player is None
            and dodgeball.possession_team is not None
            and dodgeball.possession_team != player.team
            and not (self.state.third_dodgeball == dodgeball.id and self.state.third_dodgeball_team != player.team)
        )

    def _try_catch(self, player: Player, dodgeball: DodgeBall) -> bool:
        """
        Let a beater without a ball try to catch a live opponent dodgeball touching them, see catch_probability.

        Returns:
            True if caught: the beater holds the dodgeball now. Otherwise nothing has changed and the dodgeball beats them.
        """
        if player.catch_cooldown > 0.0 or not self.may_catch(player, dodgeball):
            return False
        probability = self.catch_probability(player, player.facing, dodgeball.velocity, dodgeball.dead_velocity_threshold)
        if probability <= 0 or random.random() >= probability:
            return False
        self.logger.info("Player %s caught opponent dodgeball %s (probability %.2f)", player.id, dodgeball.id, probability)
        return self._check_dodgeball_possession_of_player(player, dodgeball)

    def _check_beats(self, player: Player, dodgeball: Ball, dodgeballs: list) -> bool:
        """
        Check if a dodgeball hits (beats) a player and handle the knockout.
        
        Called for a live dodgeball touching a player who is not knocked out.
        A beat occurs when the thrown dodgeball hits a player who:
        - Is not immune (Player.dodgeball_immunity, e.g. the keeper in their keeper zone, inbounders, claiming beaters)
        - Is on the opposing team

        On a successful beat:
        - Player is marked as knocked out
        - Any held ball is dropped and loses its team possession
        - Dodgeball is reflected off the player and keeps its team possession (it can beat further players)
        - The third dodgeball situation ends and all beat attempt times are reset

        On a reflection (same team or immunity):
        - Dodgeball is reflected and loses its team possession (dead)
        - Nothing happens for the player who just threw the ball (catch cooldown active)

        Args:
            player: The player that might be hit
            dodgeball: The dodgeball that might hit the player
            dodgeballs: All dodgeballs, to reset their beat attempt times

        Returns:
            True if player was knocked out, False otherwise
        """
        if dodgeball.holder_id is not None: # only thrown dodgeballs can beat
            return False
        if player.team == dodgeball.possession_team or player.dodgeball_immunity: # no friendly beats or immune
            if player.id == dodgeball.previous_thrower_id and player.catch_cooldown > 0.0:
                return False # beater still throwing dodgeball
            dodgeball.possession_team = None
            # reflecting dodgeball even by own player
            normal = Vector2(
                dodgeball.position.x - player.position.x,
                dodgeball.position.y - player.position.y
            )
            normal_mag = (normal.x**2 + normal.y**2) ** 0.5
            normal.x /= normal_mag
            normal.y /= normal_mag
            # print(f'normal: {normal.x}, {normal.y}, before reflect vel: {dodgeball.velocity.x}, {dodgeball.velocity.y}, after reflect vel: {dodgeball.velocity.reflect(normal, dodgeball.reflect_velocity_loss).x} {dodgeball.velocity.reflect(normal, dodgeball.reflect_velocity_loss).y}')
            dodgeball.velocity = dodgeball.velocity.reflect(normal, dodgeball.reflect_velocity_loss)
            return False
        else:
            player.is_knocked_out = True
            if self.stats is not None:
                self.stats.on_beat(dodgeball)
            if player.has_ball: # drop ball if holding one
                ball = self.state.get_ball(player.has_ball)
                ball.holder_id = None
                ball.velocity.x = 0
                ball.velocity.y = 0
                ball.possession_team = None
                if ball.ball_type == BallType.VOLLEYBALL:
                    ball.drive.is_loose_exempt = True # stripped by a beat: moving back is no reset
                self.logger.info("Player %s dropped ball %s due to knockout", player.id, ball.id)
                player.has_ball = None
            # dodgeball.possession_team = None # Only one beat at once?
            normal = Vector2(
                dodgeball.position.x - player.position.x,
                dodgeball.position.y - player.position.y
            )
            normal_mag = (normal.x**2 + normal.y**2) ** 0.5
            normal.x /= normal_mag
            normal.y /= normal_mag
            dodgeball.velocity = dodgeball.velocity.reflect(normal, dodgeball.reflect_velocity_loss)
            self.logger.info("Player %s was knocked out by dodgeball %s", player.id, dodgeball.id)
            for dodgeball in dodgeballs:
                dodgeball.beat_attempt_time = 0.0 # reset beat attempt time
            self.state.potential_third_dodgeball_interference_kwargs = {'player_id': None, 'dodgeball_id': None} # reset third dodgeball interference kwargs
            self.state.third_dodgeball = None
            self.state.third_dodgeball_team = None
            return True
        

    # def _check_ball_collisions(self) -> None:
    #     """Check if players can pick up nearby balls."""

    #                     elif other_id in self.state.balls.keys():
    #                         ball = self.state.balls[other_id]
    #                         # Ignore ball-ball collisions for now
    #                         continue

    def _is_dodgeball_third(self, dodgeballs_per_team) -> bool:
        """
        Determine whether the dead dodgeball becomes a third-dodgeball.

        That is the case if one team holds the other two dodgeballs. The other team is then
        stored in state.third_dodgeball_team.

        Args:
            dodgeballs_per_team: Dodgeball ids by ownership state, as built in _check_third_dodgeball
                (keys hold_dodgeballs_<team>, thrown_dodgeballs_<team> and dead_dodgeballs).

        Returns:
            True if a third-dodgeball situation exists, False otherwise.
        """
        if len(dodgeballs_per_team['dead_dodgeballs']) == 1:
            if len(dodgeballs_per_team[f'hold_dodgeballs_{self.state.team_0}']) == 2 and len(dodgeballs_per_team[f'hold_dodgeballs_{self.state.team_1}']) == 0:
                self.state.third_dodgeball_team = self.state.team_1
                return True
            elif len(dodgeballs_per_team[f'hold_dodgeballs_{self.state.team_0}']) == 0 and len(dodgeballs_per_team[f'hold_dodgeballs_{self.state.team_1}']) == 2:
                self.state.third_dodgeball_team = self.state.team_0
                return True
        return False

    def _check_third_dodgeball(self, dt) -> None:
        """
        Enforce the rule that only 2 dodgeballs can be held by one team at once.
        
        When 3 dodgeballs exist, one team holds 2 of them and the third is dead:
        - The third dodgeball is automatically assigned to the other team
        - This prevents one team from accumulating all balls and denying the other team play
        - The assignment lasts until the other team holds or has thrown any dodgeball, or a beat
          (_check_beats). It stays if the possessing team throws one of its two dodgeballs.

        Also advances the beat attempt times and penalizes a potential interference once one exceeds
        state.beat_attempt_time_limit.

        Args:
            dt: Game seconds since the last update.
        """

        def is_still_third_dodgeball(dodgeballs_per_team):
            """
            Return whether the assigned team still has no dodgeball.

            If so, also starts the beat attempt time of the dodgeballs thrown by the possessing team.
            """
            if len(dodgeballs_per_team[f'hold_dodgeballs_{self.state.third_dodgeball_team}'] + dodgeballs_per_team[f'thrown_dodgeballs_{self.state.third_dodgeball_team}']) > 0:
                # team without dodgeball got one
                return False
            else:
                if self.state.third_dodgeball_team == self.state.team_0:
                    dodgeball_possessing_team = self.state.team_1
                else:
                    dodgeball_possessing_team = self.state.team_0
                # if len(dodgeballs_per_team[dodgeball_possessing_team]) == 0:
                #     # not holding dodgeballs anymore. Is it really loosing third dodgeball after rulebook? -> No third dodgeball still exists
                #     return False
                # when thrown still possesion
                thrown_dodgeball_ids = dodgeballs_per_team[f'thrown_dodgeballs_{dodgeball_possessing_team}']
                for thrown_dodgeball_id in thrown_dodgeball_ids:
                    thrown_dodgeball = self.state.balls[thrown_dodgeball_id]
                    if thrown_dodgeball.holder_id is None: # thrown
                        if thrown_dodgeball.beat_attempt_time == 0.0:
                            # "initialize" beat_attempt_time
                            thrown_dodgeball.beat_attempt_time = dt
                            self.logger.debug("Initiating beat attempt time for dodgeball %s", thrown_dodgeball.id)

                
                    # reasonable beat attempt 
                    # get thrown bludger in dodgeball_team possesion
                    # 
                    #  and check if throw line to certain length close enough to nearest chaser
                    # option 1: check distance throw to chaser positions at throw
                    # option 2: include their current velocity at throw
                    ## favorite option 3: monitor closest distance until beat or velocity below threshold
                    pass
            return True

        dodgeballs = self.state.dodgeballs
        if self.penalty_logic is not None and THIRD_DODGEBALL in self.penalty_logic.disabled_rules:
            # end a situation from before the rule was switched off
            self.state.third_dodgeball = None
            self.state.third_dodgeball_team = None
            self.state.potential_third_dodgeball_interference_kwargs = {'player_id': None, 'dodgeball_id': None}
            for dodgeball in dodgeballs:
                dodgeball.beat_attempt_time = 0.0
            return
        # if len(dodgeballs) == 0:
        #     return # no dodgeball exist
        if len(dodgeballs) == 3:
        # potential_number_third_dodgeballs = len(dodgeballs) // 2
            
        # check for third dodgeballs
            dodgeballs_per_team = {
                f'hold_dodgeballs_{self.state.team_0}': [],
                f'hold_dodgeballs_{self.state.team_1}': [],
                f'thrown_dodgeballs_{self.state.team_0}': [],
                f'thrown_dodgeballs_{self.state.team_1}': [],
                'dead_dodgeballs': [],
                }
            for dodgeball in dodgeballs:
                if dodgeball.beat_attempt_time > 0:
                    dodgeball.beat_attempt_time += dt
                    if dodgeball.beat_attempt_time > self.state.beat_attempt_time_limit:
                        if self.state.potential_third_dodgeball_interference_kwargs['player_id'] is not None:
                            # third dodgeball interference
                            player = self.state.players[self.state.potential_third_dodgeball_interference_kwargs['player_id']]
                            # reset beat attempt times
                            dodgeball = self.state.balls[self.state.potential_third_dodgeball_interference_kwargs['dodgeball_id']]
                            # set beat attempt time to 0 to allow interference
                            dodgeball.beat_attempt_time = 0.0
                            self.penalty_logic._third_dodgeball_interference(player, dodgeball)
                if dodgeball.possession_team is None:
                    dodgeballs_per_team['dead_dodgeballs'].append(dodgeball.id)
                elif dodgeball.holder_id is not None:
                    holder = self.state.players[dodgeball.holder_id]
                    dodgeballs_per_team[f'hold_dodgeballs_{holder.team}'].append(dodgeball.id)
                else:
                    dodgeballs_per_team[f'thrown_dodgeballs_{dodgeball.possession_team}'].append(dodgeball.id)
            if self.state.third_dodgeball is None:
                if self._is_dodgeball_third(dodgeballs_per_team):
                    third_dodgeball_id = dodgeballs_per_team['dead_dodgeballs'][0]
                    # third_dodgeball = self.state.balls[third_dodgeball_id]
                    self.state.third_dodgeball = third_dodgeball_id
                    self.logger.info("Third dodgeball %s assigned to team %s", third_dodgeball_id, self.state.third_dodgeball_team)
            else:
                # third dodgeball exists
                # checks if still third dodgeball
                if not is_still_third_dodgeball(dodgeballs_per_team):
                    self.state.third_dodgeball = None
                    self.state.third_dodgeball_team = None
                    # reset beat attempt times and potential interference
                    for dodgeball in dodgeballs:
                        dodgeball.beat_attempt_time = 0.0
                    self.state.potential_third_dodgeball_interference_kwargs = {'player_id': None, 'dodgeball_id': None}
                    self.logger.info("No longer third dodgeball situation")


            # -> check for other events:




