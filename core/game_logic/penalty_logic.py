"""Penalty rules of GameLogic: delay of game, resets, turnovers, third dodgeball interference and the referee calls."""
import logging
import random
from core.game_state import GameState
from core.entities import Player, Ball, VolleyBall, DodgeBall, Vector2, PlayerRole, BallType

BASE_LOGGER = logging.getLogger('quadball.game_logic')

# Rules that can be switched off (PenaltyLogic.disabled_rules)
OUT_OF_BOUNDS = 'out_of_bounds' # off: the volleyball and its carrier stop at the boundary like at a wall, nobody inbounds
STALLED_VOLLEYBALL = 'stalled_volleyball'
DELAY_OF_GAME = 'delay_of_game'
RESETS = 'resets'
THIRD_DODGEBALL = 'third_dodgeball' # off: no dodgeball is assigned to a team, so no interference either
SWITCHABLE_RULES = frozenset((OUT_OF_BOUNDS, STALLED_VOLLEYBALL, DELAY_OF_GAME, RESETS, THIRD_DODGEBALL))


class PenaltyLogic:
    """
    Enforces penalties, turnovers, resets, and delay-of-game rules, and queues the referee calls for the clients.

    Attributes:
        state: Shared GameState instance for rule evaluation and updates.
        announcements: Queued referee calls, see pop_announcements.
        disabled_rules: Those of SWITCHABLE_RULES that do not apply (scenes of the tutorial). Empty in a game;
            not part of the game state, so copies of the game logic apply all rules.
    """

    def __init__(self, game_state: GameState, logger: logging.Logger | None = None):
        """
        Initialize penalty rule handling.

        Args:
            game_state: The active GameState instance.
            logger: Logger to use. If None, uses BASE_LOGGER.
        """
        self.state = game_state
        self.logger = logger or BASE_LOGGER
        # Referee calls since the last pop (penalty turnovers, inbounding), broadcast to clients by the game loop
        self.announcements: list[dict] = []
        self.disabled_rules: frozenset[str] = frozenset()

    def announce_turnover(self, rule: str, position: Vector2, balls: list[Ball], back_to_hoops: list[Player] | None = None) -> None:
        """
        Queue a penalty turnover for the clients to show and announce.

        Args:
            rule: Key of the rule that caused the turnover (e.g. 'delay_of_game').
            position: Where the infringement happened.
            balls: Balls designated for turnover; balls without a receiver are left out.
            back_to_hoops: Players sent back to hoops by the penalty.
        """
        self.announcements.append({
            'type': 'penalty_turnover',
            'rule': rule,
            'x': float(position.x),
            'y': float(position.y),
            'balls': [ball.ball_type.value for ball in balls if ball is not None and ball.turnover_to_player is not None],
            'back_to_hoops': [player.role.value for player in back_to_hoops or []],
        })

    def announce_reset(self, team: int, position: Vector2) -> None:
        """
        Queue the call of the first legal reset of a drive ("reset used").

        Args:
            team: The resetting team.
            position: Where the volleyball crossed the restrictor line.
        """
        self.announcements.append({'type': 'reset', 'team': team, 'x': float(position.x), 'y': float(position.y)})

    def announce_inbounding(self, team: int) -> None:
        """
        Queue the call of the team inbounding an out-of-bounds volleyball.

        Args:
            team: The inbounding team.
        """
        self.announcements.append({'type': 'inbounding', 'team': team})

    def announce_delay_of_game_warning(self, team: int, position: Vector2) -> None:
        """Queue the warning for delay of game of `team`, shown at `position`."""
        self.announcements.append({'type': 'delay_of_game_warning', 'team': team, 'x': float(position.x), 'y': float(position.y)})

    def pop_announcements(self) -> list[dict]:
        """Return and clear the queued referee calls."""
        announcements = self.announcements
        self.announcements = []
        return announcements

    def _check_delay_of_game(self, dt: float) -> None:
        """
        Check if volleyball not advanced enough in own half and enforce delay of game penalty.

        volleyball.delay_of_game_timer grows by dt times the velocity missing to the required forward
        velocity (so it is a distance in m, not a time) and shrinks while the volleyball is faster, except
        for a keeper with dodgeball immunity. It is reset when the rule does not apply (see _check_delay_velocity).
        At state.delay_of_game_time_limit the possession team gets a warning, or a volleyball turnover
        once its warnings are used up, and the timer starts again at 0.

        Args:
            dt: Delta game time since last frame in seconds
        """
        volleyball = self.state.volleyball
        if DELAY_OF_GAME in self.disabled_rules:
            if volleyball is not None:
                volleyball.delay_of_game_timer = 0.0
            return

        def _check_delay_velocity(volleyball: VolleyBall) -> bool|float:
            """
            Return how far the volleyball is below the required forward velocity.

             Args:
                 volleyball: The volleyball to check

             Returns:
                 Required minus current forward velocity in m per game second (negative: fast enough).
                 None if the rule does not apply: the volleyball is dead, inbounded, in turnover, without
                 possession team or outside the own half, or too slow with an opponent chaser/keeper close to it.
            """
            if not volleyball:
                return None
            if volleyball.is_dead:
                return None # Dead volleyball cannot incur delay of game
            if volleyball.inbounder is not None:
                return None # Inbounding volleyball cannot incur delay of game
            if volleyball.turnover_to_player is not None:
                return None # volleyball in turnover cannot incur delay of game
            if volleyball.possession_team is None:
                return None # So far unpossessed volleyball cannot incur delay of game
            if volleyball.possession_team == self.state.team_0:
                delay_velocity = self.state.delay_of_game_velocity_x_threshold - volleyball.velocity.x
            else:
                delay_velocity = self.state.delay_of_game_velocity_x_threshold + volleyball.velocity.x
            if volleyball.possession_team == self.state.team_0 and volleyball.position.x < self.state.midline_x: # if volleyball in own half 
                if delay_velocity < 0: # if volleyball moving forward enough return negative delay velocity
                    return delay_velocity
            elif volleyball.possession_team == self.state.team_1 and volleyball.position.x > self.state.midline_x: # if volleyball in own half
                if delay_velocity < 0: # if volleyball moving forward enough + use the inverse for team 1 
                    return delay_velocity
            else:
                 return None # volleyball not in own half
            for other_id, distance in self.state.squared_distances_ball_player[volleyball.id]:
                player = self.state.players[other_id]
                if player.team != volleyball.possession_team:
                    if player.role == PlayerRole.CHASER or player.role == PlayerRole.KEEPER:
                        if distance < self.state.no_delay_of_game_opponent_chaser_squared_distance_threshold:
                            return None # opponent player close enough to volleyball to prevent delay of game
                    elif player.role == PlayerRole.BEATER and player.has_ball is not None:
                        if distance < self.state.no_delay_of_game_opponent_beater_squared_distance_threshold:
                            return None # opponent loaded beater close enough to volleyball to prevent delay of game
                        else:
                            break # no need to check further players
            return delay_velocity # return how much below threshold the volleyball is
        # delay velocity as weighting factor how severve the delay of game is
        delay_velocity = _check_delay_velocity(volleyball)
        if delay_velocity is None:
            volleyball.delay_of_game_timer = 0.0
        elif delay_velocity > 0:
            volleyball.delay_of_game_timer += dt * delay_velocity
            if volleyball.delay_of_game_timer >= self.state.delay_of_game_time_limit:
                if self.state.delay_of_game_warnings.get(volleyball.possession_team) is None:
                    self.state.delay_of_game_warnings[volleyball.possession_team] = 0
                self.state.delay_of_game_warnings[volleyball.possession_team] += 1
                if self.state.delay_of_game_warnings[volleyball.possession_team] <= self.state.max_delay_of_game_warnings:
                    self.logger.warning(
                        "Warning %s for delay of game on team %s",
                        self.state.delay_of_game_warnings[volleyball.possession_team],
                        volleyball.possession_team,
                    )
                    self.announce_delay_of_game_warning(volleyball.possession_team, volleyball.position)
                else:
                    # Delay of game penalty
                    self.logger.warning("Delay of game penalty on team %s", volleyball.possession_team)
                    # initiate volleyball turnover
                    self._designate_turnover(volleyball)
                    self.announce_turnover('delay_of_game', volleyball.position, [volleyball])
                    # TODO implement blue card penalty
                volleyball.delay_of_game_timer = 0.0
        else:
            if volleyball is not None:
                possessing_player = self.state.players.get(volleyball.holder_id)
                # check if protected keeper, if yes no reset of timer (protected keeper has to advance directly)
                protected_keeper = False
                if possessing_player is not None:
                    if possessing_player.role == PlayerRole.KEEPER:
                        if possessing_player.dodgeball_immunity:
                            protected_keeper = True
                if not protected_keeper:
                    volleyball.delay_of_game_timer += dt * delay_velocity # less than building up due to threshold velocity
                    volleyball.delay_of_game_timer = max(0, volleyball.delay_of_game_timer) # clip to 0
                

    def _check_resets(self) -> None:
        """
        Count resets of the volleyball and turn over illegal ones.

        The restrictor lines of the drive team are their own keeper zone line and the midline.
        A reset is the volleyball moving from completely in front of a restrictor line to
        completely behind it (toward the own hoops); a holder counts as part of the volleyball.
        One reset per drive is legal and announced, the next one is an illegal reset:
        volleyball turnover. A single move across both lines is two resets.

        No resets are counted while the volleyball is dead (including the midline crossing that
        makes it alive, see VolleyballLogic.make_volleyball_alive), inbounded or in turnover, while
        it is loose after a defender deflected or beat it loose, and right after the start of
        a drive, while only its initiator had the volleyball (`reset_drive_start_grace`).
        """
        volleyball = self.state.volleyball
        if volleyball is None:
            return
        drive = volleyball.drive
        if drive.team is None:
            return # no possession yet
        counts = not (volleyball.is_dead or volleyball.inbounder is not None or volleyball.turnover_to_player is not None)
        holder = self.state.players.get(volleyball.holder_id) if volleyball.holder_id is not None else None
        if RESETS in self.disabled_rules:
            counts = False
        if holder is None and drive.is_loose_exempt:
            counts = False
        if drive.possessions <= 1 and self.state.game_time - drive.start_time <= self.state.reset_drive_start_grace:
            counts = False
        # coordinate along the attacking direction of the drive team, larger = further forward
        sign = 1 if drive.team == self.state.team_0 else -1
        back = sign * volleyball.position.x - volleyball.radius
        front = sign * volleyball.position.x + volleyball.radius
        if holder is not None:
            back = min(back, sign * holder.position.x - holder.radius)
            front = max(front, sign * holder.position.x + holder.radius)
        keeper_zone_x = self.state.keeper_zone_x_0 if drive.team == self.state.team_0 else self.state.keeper_zone_x_1
        crossings = 0
        for line, line_x in (('keeper_zone', keeper_zone_x), ('midline', self.state.midline_x)):
            if back > sign * line_x:
                side = 1
            elif front < sign * line_x:
                side = -1
            else:
                continue # on the line, keeps the side it came from
            if counts and side == -1 and drive.line_sides.get(line) == 1:
                crossings += 1
            drive.line_sides[line] = side
        if crossings == 0:
            return
        drive.resets += crossings
        if drive.resets == 1:
            self.logger.info("Reset used by team %s", drive.team)
            self.announce_reset(drive.team, volleyball.position)
        else:
            self.logger.warning("Illegal reset by team %s", drive.team)
            volleyball.possession_team = drive.team # turnover goes to the other team
            self._designate_turnover(volleyball)
            self.announce_turnover('illegal_reset', volleyball.position, [volleyball])

    def _designate_turnover(self, ball: Ball) -> None:
        """
        Designate a turnover for the ball to the opposing team.
        
        Selects the nearest eligible opposing player (volleyball: chaser or keeper, dodgeball: beater) to receive
        the ball as a turnover. The selected player must not be knocked out (they have no distances)
        and must not already hold a ball. A beater can only receive one dodgeball at a time.
        The ball is taken from its holder and flies to the selected player
        (BasicLogic.update_ball_velocities). Without an eligible player nothing changes.

        Args:
            ball: The ball to designate turnover for. Its possession_team must be the team losing the
                ball; callers set it before if needed.
        """
        for other_id, distance in self.state.squared_distances_ball_player.get(ball.id, []):
            player = self.state.players.get(other_id)
            if player is None:
                continue
            if player.team != ball.possession_team:
                if ball.ball_type == BallType.VOLLEYBALL:
                    if player.role == PlayerRole.CHASER or player.role == PlayerRole.KEEPER:
                        if not player.has_ball:
                            ball.turnover_to_player = player.id
                            self._release_turnover_ball(ball)
                            break
                elif ball.ball_type == BallType.DODGEBALL:
                    if player.role == PlayerRole.BEATER:
                        if not player.has_ball:
                            if not player.is_receiving_turnover_ball: # prevent multiple turnover balls to same player
                                ball.turnover_to_player = player.id
                                player.is_receiving_turnover_ball = True
                                self._release_turnover_ball(ball)
                                break
        # if no eligible player: no turnover

    def _release_turnover_ball(self, ball: Ball) -> None:
        """
        Take a turned over ball away from its holder.

        The former holder gets the same catch cooldown as after a throw, so a holder
        still in contact with the receiver (e.g. after being tackled) cannot recatch it.
        """
        if ball.holder_id is None:
            return
        holder = self.state.players.get(ball.holder_id)
        if holder is not None:
            holder.has_ball = False
            if holder.throw_velocity > 1e-2:
                holder.catch_cooldown = 2 * holder.radius / holder.throw_velocity * holder.max_speed * 2.5
        ball.holder_id = None

    def _third_dodgeball_interference(self, player, dodgeball):
        """
        Apply third-dodgeball interference rules for an illegal pickup.

        If the dodgeball has a running beat attempt time, only a potential interference is stored
        (see DodgeballLogic._check_third_dodgeball). Otherwise the penalty is applied at once: the
        player goes back to hoops (knocked out), and the volleyball, the third dodgeball and one more
        dodgeball are turned over to the other team. This one is preferably already with the other
        team, else a dead one. The third dodgeball situation ends.

        Args:
            player: The player committing interference.
            dodgeball: The third dodgeball the player tried to pick up.

        Raises:
            ValueError: If there are fewer than three dodgeballs.
        """
        if dodgeball.beat_attempt_time > 0:
            self.state.potential_third_dodgeball_interference_kwargs = {
                'dodgeball_id': dodgeball.id,
                'player_id': player.id,
            }
            self.logger.warning("Potential third dodgeball interference if beat attempt not successful")
        else:
            self.logger.warning(
                "Third dodgeball interference by team %s of player %s with dodgeball %s",
                player.team,
                player.id,
                dodgeball.id,
            )
            volleyball = self.state.volleyball
            # Back to hoops for player
            player.is_knocked_out = True
            second_dodgeball_priority = {}
            for second_dodgeball in self.state.dodgeballs:
                if second_dodgeball.id == dodgeball.id:
                    continue
                priority = 0.0
                if second_dodgeball.possession_team is None: # slight priority turnover
                    priority += 1
                elif second_dodgeball.possession_team != player.team: # dodgeball already in possession other team, high priority turnover
                    priority += 2
                if second_dodgeball.holder_id is None: # dodgeball not hold very slight priority turnover
                    priority += 0.5
                second_dodgeball_priority[second_dodgeball.id] = priority
            second_dodgeball_priority_values = list(second_dodgeball_priority.values())
            second_dodgeball_priority_keys = list(second_dodgeball_priority.keys())
            if len(second_dodgeball_priority_values) < 2:
                raise ValueError('Missing second dodgeball in third dodgeball interference.')
            if second_dodgeball_priority_values[0] > second_dodgeball_priority_values[1]:
                dodgeball_to_turnover_id = second_dodgeball_priority_keys[0]
            elif second_dodgeball_priority_values[0] < second_dodgeball_priority_values[1]:
                dodgeball_to_turnover_id = second_dodgeball_priority_keys[1]
            else: #same priority: random assignment
                random_index = random.randint(0, 1)
                dodgeball_to_turnover_id = second_dodgeball_priority_keys[random_index]
             # Volleyball and double dodgeball turnover
            dodgeball_to_turnover = self.state.balls[dodgeball_to_turnover_id]
            if volleyball is not None:
                volleyball.possession_team = player.team # turnover volleyball to other team
                self._designate_turnover(volleyball)
            dodgeball.possession_team = player.team # turnover dodgeball to other team
            dodgeball_to_turnover.possession_team = player.team # turnover dodgeball to other team
            self._designate_turnover(dodgeball)
            self._designate_turnover(dodgeball_to_turnover)
            self.announce_turnover('third_dodgeball_interference', player.position, [volleyball, dodgeball, dodgeball_to_turnover], back_to_hoops=[player])
            self.logger.info("Back to hoops, volleyball, and double dodgeball turnover")
            self.state.third_dodgeball = None
            self.state.third_dodgeball_team = None
            self.state.potential_third_dodgeball_interference_kwargs = {'player_id': None, 'dodgeball_id': None} # reset third dodgeball interference kwargs
            for dodgeball in self.state.dodgeballs:
                dodgeball.beat_attempt_time = 0.0 # reset beat attempt time