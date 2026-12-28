"""Computer player of the tutorial room: acts out the scenes that TutorialDirector stages."""
import logging
from dataclasses import replace
from typing import List, Optional

from core.game_logic.game_logic import GameLogic
from core.entities import Vector2
from computer_player.computer_player import ComputerPlayer
from computer_player.computer_player_orchestrator import ComputerPlayerOrchestrator, DefenceCall
from computer_player.moves.move import Move
from config import Config


class ScriptedComputerPlayer(ComputerPlayer):
    """
    Predictable CPU controller for the tutorial room.

    Behavior is selected by named modes set by the TutorialDirector. The default
    mode keeps every CPU player fully stopped (CPU players have min_dir=0 and
    min_speed=0, so a zero direction halts them completely).

    In the modes `free_play` and `tactics` the normal ComputerPlayerOrchestrator steers (`_delegate`). Only there the
    trainee has tactics and moves: the methods for them are passed on to it.
    """

    def __init__(self,
                 game_logic: GameLogic,
                 computer_player_log_level: int = logging.INFO,
                 logger_name: str = "computer_player",
                 skill_levels: Optional[List[str]] = None,
                 **_ignored_kwargs):
        # Swallows Config.COMPUTER_PLAYER_KWARGS passed by the generic room setup.
        super().__init__(game_logic, computer_player_log_level=computer_player_log_level, logger_name=logger_name)
        self.mode = 'idle'
        self.mode_kwargs = {}
        self._delegate: Optional[ComputerPlayerOrchestrator] = None
        self._defence_call_offset = 0 # defence calls of earlier delegates, whose numbers start at 1 again
        self.requested_move: Optional[Move] = None # mode `tactics`: the move the trainee asked for, once it has started
        self.is_request_dropped = False # mode `tactics`: a request could not be started in time
        # Skill level per team from the room lobby; only free play uses it
        # (None: the orchestrator's own default).
        self.skill_levels = list(skill_levels) if skill_levels else None

    def set_skill(self, team: int, level: str) -> None:
        """Change the skill level of one team's computer players (room lobby setting)."""
        # None means 'high' for both teams in the orchestrator
        levels = list(self.skill_levels) if self.skill_levels else ['high', 'high']
        levels[team] = level
        self.skill_levels = levels
        if self._delegate is not None and self.mode == 'free_play':
            self._delegate.set_skill(team, level)

    def set_mode(self, mode: str, **kwargs):
        """Switch the scripted behavior mode; kwargs parameterize the mode."""
        self.mode = mode
        self.mode_kwargs = kwargs
        # a held tackle would outlive its mode otherwise (only press_keeper sets it);
        # the trainee's own held tackle goes on
        for player in self.cpu_players:
            player.is_holding_tackle = False
        if self._delegate is not None and self._delegate.defence_call is not None:
            self._defence_call_offset += self._delegate.defence_call.number
        self._delegate = None
        self.requested_move = None
        self.is_request_dropped = False
        if mode == 'tactics':
            self._start_tactics()
        self.logger.debug("ScriptedComputerPlayer mode set to %s %s", mode, kwargs)

    def make_move(self, dt: float, cpu_player_ids: List[str]):
        """Run the handler of the current mode (`_mode_<mode>`), idle for an unknown mode. `dt` is in game seconds."""
        self._bind_cpu_players(cpu_player_ids)
        handler = getattr(self, f'_mode_{self.mode}', None)
        if handler is None:
            handler = self._mode_idle
        handler(dt)

    # ---- tactics of the trainee's team ----

    @property
    def defence_call(self) -> Optional[DefenceCall]:
        """The last announced defence tactic, with a number that goes on counting over the scenes."""
        call = self._delegate.defence_call if self._delegate is not None else None
        return replace(call, number=call.number + self._defence_call_offset) if call is not None else None

    @property
    def defence_choice(self) -> Optional[str]:
        """The defence tactic the trainee's team has chosen in mode `tactics`."""
        return self._delegate.defence_choices[self.mode_kwargs['team']]

    def tactics_state(self, team: int) -> Optional[dict]:
        """See ComputerPlayerOrchestrator. A scene that teaches one move (`accepted_move`) only offers that one."""
        if self._delegate is None:
            return None
        state = self._delegate.tactics_state(team)
        accepted_move = self.mode_kwargs.get('accepted_move')
        if accepted_move is not None:
            state['moves'] = {name: is_possible and name == accepted_move for name, is_possible in state['moves'].items()}
        return state

    @property
    def seeker_choice(self) -> Optional[str]:
        """The seeker tactic the trainee's team has chosen in mode `tactics`."""
        return self._delegate.beater_seeker_focus.choices[self.mode_kwargs['team']]

    def set_defence_tactic(self, team: int, tactic: str) -> bool:
        """See ComputerPlayerOrchestrator."""
        return self._delegate is not None and self._delegate.set_defence_tactic(team, tactic)

    def set_seeker_tactic(self, team: int, tactic: str) -> bool:
        """See ComputerPlayerOrchestrator."""
        return self._delegate is not None and self._delegate.set_seeker_tactic(team, tactic)

    def request_move(self, team: int, move_name: str) -> bool:
        """See ComputerPlayerOrchestrator. In a scene, only the move it teaches is accepted, and only once."""
        if self._delegate is None:
            return False
        if self.mode == 'tactics' and (move_name != self.mode_kwargs.get('accepted_move') or self.requested_move is not None):
            return False
        return self._delegate.request_move(team, move_name)

    def freeze(self) -> None:
        """Mode `tactics`: everybody stops; the tactics stay on the trainee's screen."""
        self.mode_kwargs['is_frozen'] = True

    # ---- helpers ----

    def _stop(self, player):
        """Zero the player's steering direction."""
        player.direction.x = 0
        player.direction.y = 0

    def _steer(self, player, x: float, y: float, stop_distance: float = 0.6, speed: float = None) -> bool:
        """
        Steer a player toward (x, y). Returns True once within stop_distance.

        speed: optional 0..1 direction magnitude — sub-1 values make the player
        move slower (steady-state velocity scales with direction magnitude).
        """
        dx = x - player.position.x
        dy = y - player.position.y
        distance = (dx * dx + dy * dy) ** 0.5
        if distance <= stop_distance:
            self._stop(player)
            return True
        if speed is not None and distance > 0:
            player.direction = Vector2(dx / distance * speed, dy / distance * speed)
        else:
            player.direction = Vector2(dx, dy)
        return False

    def _stop_all_except(self, active_ids):
        """Stop every CPU player (seekers are not steered here) whose id is not in `active_ids`."""
        for player in self.cpu_players:
            if player.id not in active_ids:
                self._stop(player)

    def _get_player(self, player_id):
        """The player with this id, or None (also for a None id)."""
        return self.logic.state.players.get(player_id)

    # ---- modes ----

    def _mode_idle(self, dt: float):
        """Everybody stands still."""
        for player in self.cpu_players:
            self._stop(player)

    def _mode_hold_positions(self, dt: float):
        """Steer each CPU to its assigned target position; targets: {player_id: (x, y)}."""
        targets = self.mode_kwargs.get('targets', {})
        for player in self.cpu_players:
            target = targets.get(player.id)
            if target is None:
                self._stop(player)
            else:
                self._steer(player, target[0], target[1])

    def _mode_pass_receiver(self, dt: float):
        """One teammate waits at home and catches a volleyball thrown by the trainee."""
        receiver_id = self.mode_kwargs.get('receiver_id')
        self._stop_all_except({receiver_id})
        self._receive_pass(receiver_id, self.mode_kwargs.get('trainee_id'), self.mode_kwargs.get('home'))

    def _mode_press_keeper(self, dt: float):
        """
        An enemy chaser keeps tackling the trainee keeper while they hold the volleyball,
        a teammate waits for the pass. Used for the protected keeper demo: in their zone,
        the keeper's first possession of the drive cannot be tackled.
        """
        presser_id = self.mode_kwargs.get('presser_id')
        receiver_id = self.mode_kwargs.get('receiver_id')
        trainee_id = self.mode_kwargs.get('trainee_id')
        self._stop_all_except({presser_id, receiver_id})
        self._receive_pass(receiver_id, trainee_id, self.mode_kwargs.get('home'))
        presser = self._get_player(presser_id)
        trainee = self._get_player(trainee_id)
        if presser is None or trainee is None or presser.is_knocked_out:
            return
        if trainee.has_ball:
            presser.is_holding_tackle = True
            # creep into contact, so the keeper is not shoved out of position
            dx = trainee.position.x - presser.position.x
            dy = trainee.position.y - presser.position.y
            close = (dx * dx + dy * dy) ** 0.5 < presser.radius + trainee.radius + 0.5
            self._steer(presser, trainee.position.x, trainee.position.y, stop_distance=0.0, speed=0.05 if close else 0.5)
        else:
            presser.is_holding_tackle = False
            self._stop(presser)

    def _receive_pass(self, receiver_id, trainee_id, home):
        """The receiver waits at home and catches (or chases down) a volleyball thrown by the trainee."""
        receiver = self._get_player(receiver_id)
        if receiver is None:
            return
        volleyball = self.logic.state.volleyball
        if receiver.has_ball:
            self._stop(receiver)
            return
        thrown_by_trainee = (
            volleyball is not None
            and volleyball.holder_id is None
            and volleyball.previous_thrower_id == trainee_id
        )
        if thrown_by_trainee:
            # Chase the throw (also recovers wayward passes).
            self._steer(receiver, volleyball.position.x, volleyball.position.y, stop_distance=0.1)
        elif home is not None:
            self._steer(receiver, home[0], home[1])
        else:
            self._stop(receiver)

    def _mode_walk_waypoints(self, dt: float):
        """One CPU strolls back and forth along waypoints (used as tackle/beat target)."""
        self._stop_all_except({self.mode_kwargs.get('walker_id')})
        self._walk_waypoints()

    def _walk_waypoints(self):
        """Steer the player `walker_id` of the mode to its next waypoint."""
        waypoints = self.mode_kwargs.get('waypoints', [])
        speed = self.mode_kwargs.get('speed', 0.25)  # slow stroll so the trainee can catch/hit them
        walker = self._get_player(self.mode_kwargs.get('walker_id'))
        if walker is None or not waypoints or walker.is_knocked_out:
            return
        index = self.mode_kwargs.get('_index', 0) % len(waypoints)
        x, y = waypoints[index]
        if self._steer(walker, x, y, stop_distance=1.0, speed=speed):
            self.mode_kwargs['_index'] = (index + 1) % len(waypoints)

    def _mode_throw_at_trainee(self, dt: float):
        """
        Enemy beaters hunt the trainee with dodgeballs until the trainee is beaten.

        The TutorialDirector adds further beaters to `beater_ids` while the trainee keeps dodging.
        """
        beater_ids = self.mode_kwargs.get('beater_ids', [])
        trainee = self._get_player(self.mode_kwargs.get('trainee_id'))
        throw_range = self.mode_kwargs.get('throw_range', 3.0)
        self._stop_all_except(set(beater_ids))
        if trainee is None:
            return
        beaters = [beater for beater in map(self._get_player, beater_ids)
                   if beater is not None and not beater.is_knocked_out]
        fetched_ids = set() # everybody without a dodgeball fetches another one
        for beater in beaters:
            if trainee.is_knocked_out:
                self._stop(beater)
                continue
            if beater.has_ball:
                dx = trainee.position.x - beater.position.x
                dy = trainee.position.y - beater.position.y
                if (dx * dx + dy * dy) <= throw_range * throw_range:
                    self._stop(beater)
                    self.logic.process_action_logic.process_throw_action(beater.id, Vector2(dx, dy))
                else:
                    self._steer(beater, trainee.position.x, trainee.position.y, stop_distance=throw_range * 0.8)
                continue
            free_dodgeballs = [dodgeball for dodgeball in self.logic.state.dodgeballs
                               if dodgeball.holder_id is None and dodgeball.id not in fetched_ids]
            if not free_dodgeballs:
                self._stop(beater)
                continue
            nearest = min(free_dodgeballs, key=lambda ball: (ball.position.x - beater.position.x) ** 2
                          + (ball.position.y - beater.position.y) ** 2)
            fetched_ids.add(nearest.id)
            self._steer(beater, nearest.position.x, nearest.position.y, stop_distance=0.1)

    def _arm(self, player, ball) -> bool:
        """
        Put a free dodgeball straight into a beater's hands.

        The barrage demo keeps its beaters posted at fixed spots, so they never
        walk over to fetch what they threw; scripted re-arming keeps the rhythm
        steady and the keeper zone clear of loitering beaters.
        """
        if ball.holder_id is not None or player.has_ball:
            return False
        ball.holder_id = player.id
        ball.possession_team = player.team
        ball.velocity = Vector2(0, 0)
        ball.previous_thrower_id = None
        ball.position = Vector2(player.position.x, player.position.y)
        ball.previous_position = Vector2(player.position.x, player.position.y)
        player.has_ball = ball.id
        player.catch_cooldown = 0.0
        return True

    def _mode_barrage_trainee(self, dt: float):
        """
        Posted enemy beaters take turns pelting the trainee, one throw per interval.

        Used for the keeper-immunity demo: they hold fire whenever the trainee
        steps out of their keeper zone, so the "you are safe here" promise holds.
        """
        beater_ids = [pid for pid in self.mode_kwargs.get('beater_ids', []) if self._get_player(pid)]
        trainee_id = self.mode_kwargs.get('trainee_id')
        interval = self.mode_kwargs.get('interval', 2.0 * Config.GAME_TIME_TO_REAL_TIME_RATIO)
        self._stop_all_except(set(beater_ids))
        trainee = self._get_player(trainee_id)
        for beater_id in beater_ids:
            self._stop(self._get_player(beater_id))  # they throw from their posts
        if trainee is None or not beater_ids:
            return

        cooldown = self.mode_kwargs.get('_cooldown', 0.0) - dt
        self.mode_kwargs['_cooldown'] = cooldown
        if cooldown > 0 or not trainee.dodgeball_immunity:
            return

        index = self.mode_kwargs.get('_next', 0) % len(beater_ids)
        beater = self._get_player(beater_ids[index])
        if beater is None or beater.is_knocked_out:
            self.mode_kwargs['_next'] = index + 1
            return
        if not beater.has_ball:
            for dodgeball in self.logic.state.dodgeballs:
                if self._arm(beater, dodgeball):
                    break
        if not beater.has_ball:
            return  # every dodgeball still in flight; try again next tick
        self.logic.process_action_logic.process_throw_action(beater.id, Vector2(
            trainee.position.x - beater.position.x,
            trainee.position.y - beater.position.y,
        ))
        self.mode_kwargs['_next'] = index + 1
        self.mode_kwargs['_cooldown'] = interval

    def _mode_score_and_restart(self, dt: float):
        """One enemy chaser carries the volleyball to the hoops and scores."""
        scorer_id = self.mode_kwargs.get('scorer_id')
        hoop_team = self.mode_kwargs.get('hoop_team', 0)
        self._stop_all_except({scorer_id})
        scorer = self._get_player(scorer_id)
        if scorer is None or scorer.is_knocked_out:
            return
        volleyball = self.logic.state.volleyball
        if volleyball is None:
            return
        hoop = self.logic.state.hoops.get(f'hoop_{hoop_team}_center')
        if hoop is None:
            return
        if scorer.has_ball == volleyball.id:
            dx = hoop.position.x - scorer.position.x
            dy = hoop.position.y - scorer.position.y
            if (dx * dx + dy * dy) <= 5.0 * 5.0:
                self._stop(scorer)
                self.logic.process_action_logic.process_throw_action(scorer.id, Vector2(dx, dy))
            else:
                self._steer(scorer, hoop.position.x, hoop.position.y, stop_distance=4.0)
        elif volleyball.holder_id is None and not volleyball.is_dead:
            # Missed shot: fetch the ball and retry.
            self._steer(scorer, volleyball.position.x, volleyball.position.y, stop_distance=0.1)
        else:
            self._stop(scorer)

    def _mode_third_dodgeball_cheat(self, dt: float):
        """
        An enemy beater commits third-dodgeball interference on cue.

        After a short pause they lob their own dodgeball back at their hoops —
        aimed at nobody, so it is no beat attempt — and then walk onto the free
        third dodgeball, which is what triggers the penalty. Had the dumped ball
        been a genuine beat attempt, seizing the third one would have been legal
        until that attempt failed.
        """
        cheater_id = self.mode_kwargs.get('cheater_id')
        delay = self.mode_kwargs.get('delay', 4.0 * Config.GAME_TIME_TO_REAL_TIME_RATIO)
        self._stop_all_except({cheater_id})
        cheater = self._get_player(cheater_id)
        if cheater is None or cheater.is_knocked_out:
            return
        elapsed = self.mode_kwargs.get('_elapsed', 0.0) + dt
        self.mode_kwargs['_elapsed'] = elapsed
        if elapsed < delay:
            self._stop(cheater)
            return
        if cheater.has_ball:
            hoop = self.logic.state.hoops.get(f'hoop_{cheater.team}_center')
            if hoop is None:
                return
            self._stop(cheater)
            self.logic.process_action_logic.process_throw_action(cheater.id, Vector2(
                hoop.position.x - cheater.position.x,
                hoop.position.y - cheater.position.y,
            ))
            return
        # Only the assigned third dodgeball draws the penalty; the ball they
        # just dumped is fair game and must not be picked up by mistake.
        third = self.logic.state.balls.get(self.logic.state.third_dodgeball)
        if third is not None and third.holder_id is None:
            self._steer(cheater, third.position.x, third.position.y, stop_distance=0.1)
        else:
            self._stop(cheater)

    def _mode_claim_challenge(self, dt: float):
        """
        Show what claiming the third dodgeball protects against.

        The blocker keeps returning to its post in the claim path, so the free
        way visibly pushes it aside. The thrower fires once, only after the
        trainee has claimed, so the beat bounces off the claim immunity.
        """
        blocker_id = self.mode_kwargs.get('blocker_id')
        thrower_id = self.mode_kwargs.get('thrower_id')
        trainee_id = self.mode_kwargs.get('trainee_id')
        throw_range = self.mode_kwargs.get('throw_range', 2.6)
        self._stop_all_except({blocker_id, thrower_id})
        blocker = self._get_player(blocker_id)
        post = self.mode_kwargs.get('blocker_post')
        if blocker is not None and post is not None and not blocker.is_knocked_out:
            self._steer(blocker, post[0], post[1], stop_distance=0.3)
        thrower = self._get_player(thrower_id)
        trainee = self._get_player(trainee_id)
        if thrower is None or trainee is None:
            return
        self._stop(thrower)
        if self.mode_kwargs.get('_thrown') or not thrower.has_ball or not trainee.is_claiming:
            return
        dx = trainee.position.x - thrower.position.x
        dy = trainee.position.y - thrower.position.y
        distance = (dx * dx + dy * dy) ** 0.5
        if distance > throw_range:
            return
        # Lead the running trainee so the throw actually connects.
        flight_time = distance / max(thrower.throw_velocity, 1e-3)
        self.logic.process_action_logic.process_throw_action(thrower.id, Vector2(
            dx + trainee.velocity.x * flight_time,
            dy + trainee.velocity.y * flight_time,
        ))
        self.mode_kwargs['_thrown'] = True

    def _mode_free_play(self, dt: float):
        """Graduation free play: delegate to the normal computer player orchestrator."""
        if self._delegate is None:
            self._delegate = self._create_orchestrator(self.skill_levels, **Config.COMPUTER_PLAYER_KWARGS)
        self._delegate.make_move(dt, self.cpu_player_ids)

    def _create_orchestrator(self, skill_levels: Optional[List[str]], **kwargs) -> ComputerPlayerOrchestrator:
        """A normal computer player that logs like this one."""
        return ComputerPlayerOrchestrator(
            self.logic, computer_player_log_level=self.logger.level, logger_name=self.logger.name, skill_levels=skill_levels, **kwargs)

    def _start_tactics(self):
        """
        Mode `tactics`: create the orchestrator of the scene. It starts no move by itself. The trainee's team plays at the highest
        skill level and the opponents at the lowest one, so that what the trainee asks for usually works.

        Mode kwargs: team (of the trainee), steered_ids (players the orchestrator steers, the others stand still),
        choice (defence tactic at the start), box_defence_probability, seeker_choice (seeker tactic at the start),
        waits_for_tactic (everybody stands still until the trainee chooses this defence tactic),
        waits_for_request (everybody stands still until the trainee asks for a move), accepted_move (the only
        one accepted, None: none), walker_id and waypoints (a player strolling along them).
        """
        kwargs = dict(Config.COMPUTER_PLAYER_KWARGS)
        kwargs['moves'] = {name: {**params, 'start_probability_per_second': 0.0} for name, params in kwargs['moves'].items()}
        kwargs['box_defence_probability'] = self.mode_kwargs.get('box_defence_probability', 0.0)
        kwargs['high_guard_probability'] = 0.0
        skill_levels = ['high' if team == self.mode_kwargs['team'] else 'low' for team in (0, 1)]
        self._delegate = self._create_orchestrator(skill_levels, **kwargs)
        if self.mode_kwargs.get('choice') is not None:
            self._delegate.set_defence_tactic(self.mode_kwargs['team'], self.mode_kwargs['choice'])
        if self.mode_kwargs.get('seeker_choice') is not None:
            self._delegate.set_seeker_tactic(self.mode_kwargs['team'], self.mode_kwargs['seeker_choice'])
        self._delegate.observe(self.mode_kwargs['steered_ids'])

    def _mode_tactics(self, dt: float):
        """The orchestrator plays the scene, in a scene about a move from the trainee's request on. See _start_tactics."""
        steered_ids = self.mode_kwargs['steered_ids']
        is_waiting = self.mode_kwargs.get('waits_for_request') and self.requested_move is None and not self._delegate.move_requests
        is_waiting = is_waiting or self.mode_kwargs.get('waits_for_tactic') not in (None, self.defence_choice)
        if is_waiting or self.mode_kwargs.get('is_frozen'):
            self._mode_idle(dt)
            self._delegate.observe(steered_ids)
            return
        self._stop_all_except(set(steered_ids))
        self._delegate.make_move(dt, steered_ids)
        if self.requested_move is None:
            self.requested_move = next((move for move in self._delegate.active_moves if move.forced), None)
            self.is_request_dropped = bool(self.mode_kwargs.get('waits_for_request')) and self.requested_move is None and not self._delegate.move_requests
        self._walk_waypoints()
