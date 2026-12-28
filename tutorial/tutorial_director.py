"""
Server side of the tutorial: stages the practice scenes on the pitch and reports when the trainee
has completed them. The texts and the step order live in client/tutorial/steps_game.js.
"""
import logging
from typing import List, Optional

import player_switch
from config import Config
from core.entities import Player, Ball, DodgeBall, VolleyBall, VolleyballDrive, Vector2, PlayerRole
from core.game_logic.penalty_logic import (
    DELAY_OF_GAME, OUT_OF_BOUNDS, RESETS, STALLED_VOLLEYBALL, SWITCHABLE_RULES, THIRD_DODGEBALL)
from core.game_logic.process_action_logic import ProcessActionLogic
from tutorial.tactics_scenes import DEFENCE_SCENES, MOVE_SCENES, SEEKER_SCENES, TacticsScenes

logger = logging.getLogger('quadball.tutorial')

# Scenarios in which the trainee may claim the third dodgeball.
CLAIM_SCENARIOS = ('claim_practice', 'claim_rules_demo', 'free_play')

# The switchable rules that apply in a scenario: the one it explains and those explained before it. A rule that comes
# later would only confuse the trainee, so none applies in the scenarios not listed here (the beginner tutorial up to
# the step about the boundary).
SCENARIO_RULES = {
    'oob_demo': {OUT_OF_BOUNDS},
    'stalled_demo': {OUT_OF_BOUNDS, STALLED_VOLLEYBALL},
    'delay_demo': {OUT_OF_BOUNDS, STALLED_VOLLEYBALL, DELAY_OF_GAME},
    'reset_demo': {OUT_OF_BOUNDS, STALLED_VOLLEYBALL, RESETS},
    'protected_keeper_demo': {OUT_OF_BOUNDS, STALLED_VOLLEYBALL, RESETS},
    'claim_practice': SWITCHABLE_RULES - {DELAY_OF_GAME},
    'third_dodgeball_demo': SWITCHABLE_RULES - {DELAY_OF_GAME},
    'claim_rules_demo': SWITCHABLE_RULES - {DELAY_OF_GAME},
    # without delay of game: the trainee reads while the volleyball waits
    **{name: SWITCHABLE_RULES - {DELAY_OF_GAME}
       for name in ('high_guard', *MOVE_SCENES, *DEFENCE_SCENES, *SEEKER_SCENES)},
    'free_play': SWITCHABLE_RULES,
}

# Real seconds the trainee has to dodge in get_beaten until one more opponent beater joins the hunt.
DODGE_WAVE_SECONDS_REAL = 8.0

# Real seconds until the trainee gets the ball back after a throw in throw_strength_practice.
THROW_RETURN_SECONDS_REAL = 1.5

# Real seconds the game runs after "Sticks up!" until startup_practice counts as completed.
STARTUP_RUN_SECONDS_REAL = 3.0


class TutorialDirector(TacticsScenes):
    """
    Server-side scenario controller for the tutorial room.

    The client requests a scenario via a `tutorial_step` game-socket message.
    `start_scenario` stages the pitch (teleports entities, hands out balls,
    parks unused CPUs, switches the trainee's role where needed) and configures
    the ScriptedComputerPlayer mode. `tick` runs once per game tick BEFORE
    game_logic.update (so short-lived flags like tackling_player_ids are still
    visible) and returns tutorial_event messages to broadcast.

    Scenario `x` is staged by `_setup_x` and watched by `_check_x`. Scenarios without
    a check have nothing to complete here: the client moves on by itself. The scenes about tactics and
    moves are in tactics_scenes.py.
    """

    def __init__(self, room):
        self.room = room
        self.scenario: Optional[str] = None
        self._phase = 0
        self._baseline = {}
        # What the dodging waves of get_beaten added, undone by the next scenario:
        # original roles of the opponents turned into beaters, and ids of the extra dodgeballs.
        self._wave_roles = {}
        self._wave_dodgeball_ids: List[str] = []
        # Rules that do not apply right now, see SCENARIO_RULES
        self.disabled_rules = SWITCHABLE_RULES
        # Forces flag_runner_on_pitch / seeker_on_pitch every tick:
        #   False -> keep them off (most of the tutorial)
        #   True  -> keep them on (the four-headband line-up, the flag catch intro and practice)
        #   None  -> leave them to the game clock (free play)
        self.flag_seeker_phase_override: Optional[bool] = False

    # ---- accessors ----

    @property
    def state(self):
        """GameState of the tutorial room."""
        return self.room.game_state

    @property
    def trainee(self) -> Optional[Player]:
        """The player the room creator steers right now, None while they have none (e.g. before the start)."""
        player_id = getattr(self.room, 'creator_player_id', None)
        if player_id is None:
            return None
        # Follow a player switch so scenario staging targets whoever the trainee
        # actually steers (another player than their own in the switch demo and the
        # flag catch practice).
        return self.state.get_player(self.room.get_controlled_player_id(player_id))

    def _set_ai(self, mode: str, **kwargs):
        """Switch the mode of the ScriptedComputerPlayer (its `_mode_<mode>` method reads the kwargs)."""
        computer_player = self.room.computer_player
        if computer_player is not None and hasattr(computer_player, 'set_mode'):
            computer_player.set_mode(mode, **kwargs)

    def _human_controlled_ids(self) -> set:
        """Ids of the players steered by a connection."""
        return set(self.room.controlled_player_by_player.values())

    def _cpu(self, team: int, role: PlayerRole, exclude=()) -> Optional[Player]:
        """First CPU player of the team and role whose id is not in `exclude`, or None. Never a seeker, see _seeker."""
        human_controlled = self._human_controlled_ids()
        for player_id in self.room.cpu_player_ids:
            if player_id in human_controlled:
                continue
            player = self.state.get_player(player_id)
            if player is not None and player.team == team and player.role == role and player.id not in exclude:
                return player
        return None

    def _seeker(self, team: int, exclude=()) -> Optional[Player]:
        """Seekers are created outside `cpu_player_ids`, so look them up by role."""
        human_controlled = self._human_controlled_ids()
        for player in self.state.players.values():
            if (player.role == PlayerRole.SEEKER and player.team == team
                    and player.id not in exclude and player.id not in human_controlled):
                return player
        return None

    def _cpu_players(self) -> List[Player]:
        """All CPU players that no human steers, without the seekers."""
        human_controlled = self._human_controlled_ids()
        players = []
        for player_id in self.room.cpu_player_ids:
            if player_id in human_controlled:
                continue
            player = self.state.get_player(player_id)
            if player is not None:
                players.append(player)
        return players

    # ---- entity staging helpers ----

    def _teleport(self, entity, x: float, y: float):
        """Put a player or ball at (x, y) in metres, at rest. A held ball does not come along."""
        entity.position = Vector2(x, y)
        entity.previous_position = Vector2(x, y)
        entity.velocity = Vector2(0, 0)
        if isinstance(entity, Player):
            entity.direction = Vector2(0, 0)

    def _strip_ball(self, ball: Ball):
        """Release a ball from its holder and null transient possession state."""
        if ball.holder_id is not None:
            holder = self.state.get_player(ball.holder_id)
            if holder is not None and holder.has_ball == ball.id:
                holder.has_ball = False
        if ball.turnover_to_player is not None:
            receiver = self.state.get_player(ball.turnover_to_player)
            if receiver is not None:
                receiver.is_receiving_turnover_ball = False
        # An in-flight inbounding procedure keeps auto-steering the inbounder;
        # cancel it on the player side too.
        for player in self.state.players.values():
            if player.inbounding == ball.id:
                player.inbounding = None
                player.dodgeball_immunity = False
        ball.holder_id = None
        ball.velocity = Vector2(0, 0)
        ball.previous_thrower_id = None
        ball.turnover_to_player = None
        if isinstance(ball, VolleyBall):
            ball.crossed_hoop = None
            ball.inbounder = None
            ball.delay_of_game_timer = 0.0
            ball.stalled_timer = 0.0
            ball.time_since_carrier_tackled = float('inf')
            ball.drive = VolleyballDrive() # staged possessions start a fresh drive

    def _free_ball(self, ball: Ball, x: float, y: float):
        """Lay a ball at (x, y) without holder or possession; a volleyball is alive there."""
        self._strip_ball(ball)
        self._teleport(ball, x, y)
        ball.possession_team = None
        if isinstance(ball, VolleyBall):
            ball.is_dead = False

    def _give_ball(self, player: Player, ball: Ball, alive: bool = True):
        """Hand a ball to a player, mirroring the possession invariants of game logic."""
        self._strip_ball(ball)
        if player.has_ball:
            other_ball = self.state.get_ball(player.has_ball)
            if other_ball is not None:
                self._strip_ball(other_ball)
        ball.holder_id = player.id
        ball.possession_team = player.team
        player.has_ball = ball.id
        player.catch_cooldown = 0.0
        self._teleport(ball, player.position.x, player.position.y)
        if isinstance(ball, VolleyBall):
            ball.is_dead = not alive
            self.room.game_logic.volleyball_logic.register_volleyball_possession(ball, player)

    def _strip_all_balls(self):
        """Take every ball from its holder; the balls stay where they are."""
        for ball in self.state.balls.values():
            self._strip_ball(ball)

    def _reset_balls_default(self):
        """Lay all balls where they lie at the start of a match (see GameRoom._initialize_pitch)."""
        pitch_length = self.state.boundaries_x[1]
        pitch_width = self.state.boundaries_y[1]
        self._free_ball(self.state.volleyball, pitch_length / 2, pitch_width / 2)
        dodgeball_spots = [
            (pitch_length / 2, pitch_width / 4),
            (self.state.keeper_zone_x_0, pitch_width / 2),
            (self.state.keeper_zone_x_1, pitch_width / 2),
        ]
        for dodgeball, spot in zip(self.state.dodgeballs, dodgeball_spots):
            self._free_ball(dodgeball, spot[0], spot[1])

    def _clear_knockouts(self):
        """End knockouts, catch cooldowns, tackles, flag runner contact and claims of all players."""
        for player in self.state.players.values():
            player.is_knocked_out = False
            player.catch_cooldown = 0.0
            player.tackling_player_ids = []
            player.flag_runner_interaction_time = 0.0
            ProcessActionLogic.end_claim(player)

    def _reset_match_end_state(self):
        """Undo the match-ending side effects of a flag catch.

        `FlagRunnerLogic.resolve_flag_catch` freezes the match (with `is_game_live = False`
        `GameLogic.update` only runs the catch pause), after which it is over or goes into
        overtime. The tutorial is not a real match and has to keep ticking afterwards.

        `flag_catched_team` is cleared too: it is what puts the catch-review popup
        on the client and the star on the score, neither of which belongs in the
        tutorial once the demo has been passed.
        """
        self.state.is_game_live = True
        self.state.is_game_over = False
        self.state.is_overtime = False
        self.state.set_score = None
        self.state.flag_catched_team = None
        self.state.flag_catch_continue_timer = self.state.flag_catch_continue_timer_total

    def _restore_flag_runner_tuning(self):
        """
        Put the live catch odds back after the catch demo eased them. They only count in free play: in the
        other scenarios the flag cannot be caught, except in flag_catch_practice, which sets its own odds.
        """
        flag_runner = self.state.flag_runner
        if flag_runner is not None:
            in_free_play = self.flag_seeker_phase_override is None
            flag_runner.catch_probability = Config.FLAG_RUNNER_CATCH_PROBABILITY if in_free_play else 0.0
            flag_runner.interaction_time_threshold = Config.FLAG_RUNNER_INTERACTION_TIME_THRESHOLD

    def _reset_flag_seeker_positions(self):
        """Send the flag runner and every seeker back to their kick-off spots.

        Mirrors `GameRoom._initialize_flag_seeker_entities`: seekers line up on the
        far touchline, spreading outwards from the midline, the runner waits on it.
        """
        center_y = self.state.boundaries_y[1] / 2
        flag_runner = self.state.flag_runner
        if flag_runner is not None:
            flag_runner.position = Vector2(self.state.midline_x, center_y)
            flag_runner.velocity = Vector2(0, 0)
            flag_runner.direction = Vector2(0, 0)
        seeker_y = self.state.boundaries_y[1] - Config.PLAYER_RADIUS
        next_index = {self.state.team_0: 1, self.state.team_1: 1}
        for player in self.state.players.values():
            if player.role != PlayerRole.SEEKER:
                continue
            index = next_index.get(player.team, 1)
            next_index[player.team] = index + 1
            sign = -1 if player.team == self.state.team_0 else 1
            self._teleport(player, self.state.midline_x + sign * 2 * index * Config.PLAYER_RADIUS, seeker_y)

    def _park_others(self, active_ids=()):
        """Bench every CPU not needed by the current scenario at the pitch edges."""
        pitch_length = self.state.boundaries_x[1]
        pitch_width = self.state.boundaries_y[1]
        bench_index = {0: 0, 1: 0}
        for player in self._cpu_players():
            if player.id in active_ids:
                continue
            index = bench_index[player.team]
            bench_index[player.team] += 1
            if player.team == 0:
                self._teleport(player, 3 + index * 2.5, 2)
            else:
                self._teleport(player, pitch_length - 3 - index * 2.5, pitch_width - 2)

    # ---- role switching ----

    def _role_change_event(self, player: Player) -> dict:
        """tutorial_event telling the clients the new role of a player (binary state updates carry no roles)."""
        return {
            "type": "tutorial_event",
            "event": "role_change",
            "player_id": player.id,
            "role": player.role.value,
        }

    def _set_role(self, player: Player, role: PlayerRole):
        """Change a player's role, including the keeper references of the game state and the lobby entry."""
        old_role = player.role
        if old_role == role:
            return
        if old_role == PlayerRole.KEEPER:
            if player.team == self.state.team_0 and self.state.keeper_team_0 is player:
                self.state.keeper_team_0 = None
            elif player.team == self.state.team_1 and self.state.keeper_team_1 is player:
                self.state.keeper_team_1 = None
        player.role = role
        if role == PlayerRole.KEEPER:
            if player.team == self.state.team_0:
                self.state.keeper_team_0 = player
            else:
                self.state.keeper_team_1 = player
        room_entry = self.room.players.get(player.id)
        if room_entry is not None:
            room_entry["role"] = role.value

    def _swap_trainee_role(self, target_role: PlayerRole) -> List[dict]:
        """Swap roles between the trainee and a same-team CPU so team composition stays valid.

        Returns the role_change events, none if the trainee already plays `target_role`.
        """
        trainee = self.trainee
        if trainee is None or trainee.role == target_role:
            return []
        cpu = self._cpu(trainee.team, target_role)
        if cpu is None:
            return []
        old_trainee_role = trainee.role
        self._set_role(trainee, target_role)
        self._set_role(cpu, old_trainee_role)
        logger.info("Tutorial role swap: trainee -> %s, cpu %s -> %s",
                    target_role.value, cpu.id, old_trainee_role.value)
        return [self._role_change_event(trainee), self._role_change_event(cpu)]

    # ---- dodging waves ----

    def _add_dodge_wave(self) -> Optional[List[dict]]:
        """
        One more opponent beater with a dodgeball joins the hunt in get_beaten.

        The second real beater comes first, then other opponents change their position. There are only three
        dodgeballs, so later beaters bring an extra one. Returns the events, None once all opponents are hunting.
        """
        trainee = self.trainee
        opponent_team = 1 - trainee.team
        hunters = self._baseline['hunter_ids']
        events = []
        hunter = None
        for role in (PlayerRole.BEATER, PlayerRole.CHASER, PlayerRole.KEEPER):
            hunter = self._cpu(opponent_team, role, exclude=hunters)
            if hunter is not None:
                break
        if hunter is None:
            return None
        if hunter.role != PlayerRole.BEATER:
            self._wave_roles[hunter.id] = hunter.role
            self._set_role(hunter, PlayerRole.BEATER)
            hunter.dodgeball_immunity = False # nobody would take it from a former keeper
            events.append(self._role_change_event(hunter))
        hunters.append(hunter.id) # the computer player steers everybody in this list

        dodgeball = self.state.get_ball(hunter.has_ball) if hunter.has_ball else None
        if dodgeball is None and len(self.state.dodgeballs) >= len(hunters):
            # Not one in flight: it would vanish in front of the trainee.
            dodgeball = next((ball for ball in self.state.dodgeballs
                              if ball.holder_id is None and ball.possession_team is None), None)
        if dodgeball is None:
            dodgeball = self._create_extra_dodgeball()
            events.append({"type": "tutorial_event", "event": "ball_added", "ball": dodgeball.serialize()})

        # Enter where the trainee is far away, so there is time to see them coming.
        pitch_width = self.state.boundaries_y[1]
        entries = [(52, pitch_width / 2), (52, 2), (52, pitch_width - 2), (30, 2), (30, pitch_width - 2)]
        entry = max(entries, key=lambda spot: (spot[0] - trainee.position.x) ** 2 + (spot[1] - trainee.position.y) ** 2)
        self._teleport(hunter, *entry)
        self._give_ball(hunter, dodgeball)
        return events

    def _create_extra_dodgeball(self) -> DodgeBall:
        """
        Add a dodgeball beyond the three of a match, to be handed to a player at once.
        It comes last in `balls`, so the clients' ball order stays valid.
        """
        dodgeball = self.state.dodgeballs[0].copy()
        dodgeball.id = f"tutorial_dodgeball_{len(self._wave_dodgeball_ids)}"
        self.state.add_dodgeball(dodgeball)
        self._wave_dodgeball_ids.append(dodgeball.id)
        return dodgeball

    def _undo_dodge_waves(self) -> List[dict]:
        """Take the extra dodgeballs away and give the opponents their positions back. Returns the events."""
        events = []
        for ball_id in self._wave_dodgeball_ids:
            ball = self.state.balls.pop(ball_id)
            self._strip_ball(ball)
            self.state.dodgeballs.remove(ball)
            events.append({"type": "tutorial_event", "event": "ball_removed", "ball_id": ball_id})
        for player_id, role in self._wave_roles.items():
            player = self.state.get_player(player_id)
            if player.has_ball: # only beaters hold dodgeballs
                self._strip_ball(self.state.get_ball(player.has_ball))
            self._set_role(player, role)
            events.append(self._role_change_event(player))
        self._wave_dodgeball_ids = []
        self._wave_roles = {}
        return events

    # ---- scenario lifecycle ----

    def _restore_trainee_control(self):
        """Put the trainee back on their own player before staging a scenario.

        The switch demo and a flag catch practice left early leave them on a teammate;
        every other scenario stages entities around `creator_player_id`, so control is
        reset first.
        """
        creator_player_id = getattr(self.room, 'creator_player_id', None)
        if creator_player_id is None:
            return
        current_id = self.room.get_controlled_player_id(creator_player_id)
        if current_id != creator_player_id:
            player_switch.apply_switch(self.room, creator_player_id, current_id, creator_player_id)
            logger.info("Tutorial restored trainee control: %s -> %s", current_id, creator_player_id)

    def start_scenario(self, name: str) -> List[dict]:
        """Stage a named scenario. Returns tutorial_event messages to broadcast."""
        if name != 'player_switch_demo':
            self._restore_trainee_control()
        if not self.room.game_started or self.trainee is None:
            return []
        setup = self._handler('setup', name)
        if setup is None:
            logger.warning("Unknown tutorial scenario requested: %s", name)
            return []
        undo_events = self._undo_dodge_waves() + self._end_startup()
        self.scenario = name
        self._phase = 0
        self._baseline = {}
        self.disabled_rules = SWITCHABLE_RULES - SCENARIO_RULES.get(name, frozenset())
        # Switching is only for the step that teaches it and for free play; every
        # other step needs the trainee to stay on the player it staged.
        self.room.player_switch_enabled = name in ('player_switch_demo', 'free_play')
        # Same for claiming: elsewhere a claim would spoil the staging (e.g. the
        # trainee auto-running onto the ball in the third-dodgeball foul demo).
        self.room.claiming_enabled = name in CLAIM_SCENARIOS
        if name in ('lineup_all_positions', 'flag_catch_intro', 'flag_catch_practice') or name in SEEKER_SCENES:
            self.flag_seeker_phase_override = True
        elif name == 'free_play':
            self.flag_seeker_phase_override = None
        else:
            self.flag_seeker_phase_override = False
        self._apply_flag_seeker_phase()
        self._common_reset()
        events = undo_events + (setup() or [])
        logger.info("Tutorial scenario started: %s (room=%s)", name, self.room.room_id)
        return events

    def _handler(self, kind: str, name: str):
        """The method that stages (`kind` 'setup') or watches ('check') a scenario, None if there is none."""
        if name in MOVE_SCENES:
            name = 'move_scene'
        elif name in DEFENCE_SCENES:
            name = 'defence_scene'
        elif name in SEEKER_SCENES:
            name = 'seeker_scene'
        return getattr(self, f'_{kind}_{name}', None)

    def _retry(self, detail: str = 'retry') -> List[dict]:
        """Re-stage the active scenario (e.g. after the practice ball went out of bounds)."""
        name = self.scenario
        setup = self._handler('setup', name)
        self._phase = 0
        self._baseline = {}
        self._common_reset()
        events = setup() or []
        logger.info("Tutorial scenario retried: %s (room=%s)", name, self.room.room_id)
        return events + [{"type": "tutorial_event", "event": "progress", "step": name, "detail": detail}]

    def _end_startup(self) -> List[dict]:
        """Call off a running line-up of startup_practice. Returns the message that hides it on the clients."""
        was_running = self.room.is_starting_up()
        self.room.startup = None
        return [{"type": "startup", "phase": None}] if was_running else []

    def _volleyball_out_of_play(self) -> bool:
        """True when the volleyball left the practice flow (inbounding or turnover started)."""
        volleyball = self.state.volleyball
        if volleyball is None:
            return False
        return volleyball.inbounder is not None or volleyball.turnover_to_player is not None

    def _ball_resting_at_boundary(self, ball: Ball, eps: float = 0.05) -> bool:
        """True when a loose ball touches a pitch boundary (within `eps` metres), whatever its speed."""
        if ball.holder_id is not None:
            return False
        min_x, max_x = self.state.boundaries_x
        min_y, max_y = self.state.boundaries_y
        r = ball.radius
        return (ball.position.x <= min_x + r + eps or ball.position.x >= max_x - r - eps
                or ball.position.y <= min_y + r + eps or ball.position.y >= max_y - r - eps)

    def _apply_flag_seeker_phase(self):
        """Hold the flag seeker phase off (or on) regardless of the game clock.

        The floor seconds have to move with the flags: the director runs *before*
        `game_logic.update`, and `update_game_time` re-raises both flags on every
        tick once the clock is past the thresholds, which would undo the override.
        """
        if self.flag_seeker_phase_override is None:
            # Free play: hand the phase back to the game clock.
            # Same game-time floors as a regular room (see GameRoom.__init__).
            self.state.flag_runner_floor_seconds = Config.FLAG_RUNNER_FLOOR_SECONDS
            self.state.seeker_floor_seconds = Config.SEEKER_FLOOR_SECONDS
            return

        on_pitch = self.flag_seeker_phase_override
        floor_seconds = 0.0 if on_pitch else float('inf')
        self.state.flag_runner_floor_seconds = floor_seconds
        self.state.seeker_floor_seconds = floor_seconds
        self.state.flag_runner_on_pitch = on_pitch
        self.state.seeker_on_pitch = on_pitch

    def _common_reset(self):
        """Undo what earlier scenarios left behind, before every staging and retry. Balls and positions are up to the setup."""
        self._clear_knockouts()
        if self.state.volleyball is not None:
            self.state.volleyball.delay_of_game_timer = 0.0
        self.state.delay_of_game_warnings = {0: 0, 1: 0}
        self._reset_match_end_state()
        self.state.seekers_entered_time = None # the flag runner is fresh again
        self._restore_flag_runner_tuning()

    def tick(self) -> List[dict]:
        """Evaluate the active scenario's success predicate. Runs before game_logic.update."""
        # Every tick, as the start of the game creates a new game logic.
        self.room.game_logic.penalty_logic.disabled_rules = self.disabled_rules
        # Reapplied every tick: `update_game_time` would otherwise flip the phase on
        # once the tutorial room's clock passes the flag runner / seeker thresholds.
        self._apply_flag_seeker_phase()
        if self.scenario is None:
            return []
        checker = self._handler('check', self.scenario)
        if checker is None:
            return []
        try:
            return checker() or []
        except Exception:
            logger.exception("Tutorial scenario check failed: %s", self.scenario)
            return []

    def _success(self, outcome: str = 'default', stops_ai: bool = True) -> List[dict]:
        """Complete the active scenario. `outcome` lets the client pick an alternative message. `stops_ai` False: the computer players go on."""
        step = self.scenario
        self.scenario = None
        if stops_ai:
            self._set_ai('idle')
        return [{"type": "tutorial_event", "event": "success", "step": step, "outcome": outcome}]

    def _progress(self, detail: str) -> dict:
        """tutorial_event for an intermediate stage of the scenario; `detail` selects the client's text."""
        return {"type": "tutorial_event", "event": "progress", "step": self.scenario, "detail": detail}

    # ---- scenarios ----

    def _setup_idle_all(self):
        """Everybody stands still where they are; the trainee is a chaser. No check, the client moves on."""
        events = self._swap_trainee_role(PlayerRole.CHASER)
        self._set_ai('idle')
        return events

    def _setup_player_switch_demo(self):
        """Teach the two switch buttons by gathering the trainee's own line-up around them.

        `start_scenario` enables switching for this scenario (and for free play) and
        disables it again for every other one, where it also calls
        `_restore_trainee_control` so the trainee is back on their own player.
        """
        events = self._swap_trainee_role(PlayerRole.CHASER)
        self._strip_all_balls()
        self._reset_balls_default()
        trainee = self.trainee
        # Own half: team 0 defends the low-x hoops, team 1 the high-x ones.
        side = -1 if trainee.team == 0 else 1
        center_y = self.state.boundaries_y[1] / 2
        self._teleport(trainee, self.state.midline_x + side * 3.0, center_y)

        # One of every position within sight, so both Q and E have a visible target.
        layout = [
            (PlayerRole.CHASER, 6.0, -4.0),
            (PlayerRole.CHASER, 6.0, 4.0),
            (PlayerRole.KEEPER, 9.0, 0.0),
            (PlayerRole.BEATER, 3.0, -7.0),
            (PlayerRole.BEATER, 3.0, 7.0),
        ]
        targets = {}
        used = set()
        for role, offset_x, offset_y in layout:
            cpu = self._cpu(trainee.team, role, exclude=used)
            if cpu is None:
                continue
            used.add(cpu.id)
            x = self.state.midline_x + side * offset_x
            y = center_y + offset_y
            self._teleport(cpu, x, y)
            targets[cpu.id] = (x, y)

        self._park_others(active_ids=used)
        self._set_ai('hold_positions', targets=targets)
        return events

    def _setup_camera_demo(self):
        """Controls: something to look at while the client explains the cameras.

        The same gathering as the switch demo (own line-up around the trainee near the
        midline), but switching stays off: `start_scenario` only enables it by scenario
        name. There is nothing to check: the step is completed on the client, which
        knows which view is on screen.
        """
        events = self._setup_player_switch_demo()
        # A teammate carries the volleyball: a held ball to look at, and none lying next
        # to the trainee to pick up and draw referee calls with while trying the camera.
        trainee = self.trainee
        chasers = [player for player in self._cpu_players()
                   if player.team == trainee.team and player.role == PlayerRole.CHASER]
        if chasers and self.state.volleyball is not None:
            carrier = min(chasers, key=lambda player: (player.position.x - trainee.position.x) ** 2
                          + (player.position.y - trainee.position.y) ** 2)
            self._give_ball(carrier, self.state.volleyball)
        return events

    def _own_hoops(self, team: int) -> List:
        """The three hoops `team` defends."""
        return [hoop for hoop in self.state.hoops.values() if hoop.team == team]

    def _setup_hoop_blockage_demo(self):
        """The trainee chaser stands 6 m in front of their own hoops, alone, and is asked to run into them."""
        events = self._swap_trainee_role(PlayerRole.CHASER)
        trainee = self.trainee
        self._strip_all_balls()
        self._park_others()
        hoops = self._own_hoops(trainee.team)
        if hoops:
            hoop_x = hoops[0].position.x  # all own hoops share the same x
            # Face the hoops from the pitch side, clear of the blockage band.
            approach = 1 if hoop_x < self.state.midline_x else -1
            self._teleport(trainee, hoop_x + approach * 6.0, self.state.boundaries_y[1] / 2)
        self._set_ai('idle')
        return events

    def _check_hoop_blockage_demo(self):
        """Succeed once _enforce_hoop_blockage is pinning the trainee at the band edge."""
        trainee = self.trainee
        volleyball = self.state.volleyball
        if trainee is None or volleyball is None:
            return []
        # Same geometry as BoundaryLogic._enforce_hoop_blockage, which resets the
        # chaser's x to exactly hoop.x +/- margin while they push against it.
        margin = trainee.radius + volleyball.radius
        for hoop in self._own_hoops(trainee.team):
            if (abs(trainee.position.x - hoop.position.x) <= margin + 0.1
                    and abs(trainee.position.y - hoop.position.y) < hoop.radius + trainee.radius):
                return self._success()
        return []

    def _setup_pass_practice(self):
        """The volleyball lies next to the trainee, a chaser teammate waits 10 m away for the pass."""
        trainee = self.trainee
        events = self._swap_trainee_role(PlayerRole.CHASER)
        self._strip_all_balls()
        receiver = self._cpu(trainee.team, PlayerRole.CHASER)
        self._park_others({receiver.id} if receiver else ())
        self._teleport(trainee, 24, 16.5)
        self._free_ball(self.state.volleyball, 27, 16.5)
        if receiver is not None:
            self._teleport(receiver, 34, 16.5)
            self._baseline['receiver_id'] = receiver.id
            self._set_ai('pass_receiver', receiver_id=receiver.id, trainee_id=trainee.id, home=(34, 16.5))
        self._baseline['score'] = list(self.state.score)
        return events

    def _check_pass_practice(self):
        """
        Progress when the trainee has the volleyball in hand, success once the receiver holds it; retried
        after a goal or an own goal. A ball that misses stops at the boundary, where anybody can fetch it.
        """
        receiver_id = self._baseline.get('receiver_id')
        volleyball = self.state.volleyball
        if receiver_id is not None and volleyball is not None and volleyball.holder_id == receiver_id:
            return self._success()
        trainee = self.trainee
        baseline_score = self._baseline.get('score')
        if trainee is not None and baseline_score is not None:
            # Scoring either way leaves the volleyball dead with a keeper.
            if self.state.score[trainee.team] > baseline_score[trainee.team]:
                return self._retry('scored')
            if self.state.score[1 - trainee.team] > baseline_score[1 - trainee.team]:
                return self._retry('own_goal')
        if self._phase == 0 and trainee is not None and volleyball is not None and volleyball.holder_id == trainee.id:
            self._phase = 1
            return [self._progress('ball_in_hand')]
        return []

    def _setup_throw_strength_practice(self):
        """The trainee holds the volleyball at the midline, away from the hoops, nobody around: free to throw anywhere."""
        trainee = self.trainee
        events = self._swap_trainee_role(PlayerRole.CHASER)
        self._strip_all_balls()
        self._park_others()
        self._teleport(trainee, self.state.midline_x, self.state.boundaries_y[1] / 3)
        self._give_ball(trainee, self.state.volleyball)
        self._set_ai('idle')
        return events

    def _check_throw_strength_practice(self):
        """
        First a soft throw (at most half of the bar), then one with a full bar, which completes the step.
        After every other throw the trainee gets the volleyball back. A throw takes the steering along: whoever
        stands still only drops the ball, which shows no strength and does not count.
        """
        trainee = self.trainee
        volleyball = self.state.volleyball
        if trainee is None or volleyball is None:
            return []
        if volleyball.is_dead:
            # Through a hoop: back to the midline, still at the same kind of throw.
            phase = self._phase
            already_judged = self._baseline.get('ticks_since_throw') is not None
            events = self._retry()
            self._phase = phase
            # The hint about the throw stays; only running through a hoop with the ball needs one.
            return events[:-1] if already_judged else events
        if volleyball.holder_id == trainee.id:
            # The charge object keeps its final ticks after the throw removed it from the game state.
            self._baseline['charge'] = self.state.throw_charges.get(trainee.id)
            self._baseline['ticks_since_throw'] = None
            return []

        if self._baseline.get('ticks_since_throw') is None: # just thrown
            self._baseline['ticks_since_throw'] = 0
            charge = self._baseline.get('charge')
            ticks = charge.ticks if charge is not None else 0 # None: pressed and released within one tick
            direction = charge.direction if charge is not None else trainee.direction
            if direction.x ** 2 + direction.y ** 2 < 0.25:
                return [self._progress('dropped')]
            full_ticks = self.state.throw_charge_full_ticks
            if self._phase == 0:
                if ticks * 2 > full_ticks:
                    return [self._progress('too_hard')]
                self._phase = 1
                return [self._progress('soft_done')]
            return self._success() if ticks >= full_ticks else [self._progress('too_soft')]

        self._baseline['ticks_since_throw'] += 1
        if self._baseline['ticks_since_throw'] >= THROW_RETURN_SECONDS_REAL * Config.FPS:
            self._give_ball(trainee, volleyball)
        return []

    def _setup_scoring_practice(self):
        """The trainee holds the volleyball 6.5 m in front of the opponents' center hoop, nobody defends."""
        return self._stage_scoring(behind=False)

    def _setup_scoring_behind_practice(self):
        """Same drill, but the trainee starts on the far side of the hoops."""
        return self._stage_scoring(behind=True)

    def _stage_scoring(self, behind: bool):
        """Stage a scoring practice: the trainee with the volleyball in front of or behind the opponents' hoops."""
        trainee = self.trainee
        events = self._swap_trainee_role(PlayerRole.CHASER)
        self._strip_all_balls()
        self._park_others()
        hoop = self.state.hoops.get(f'hoop_{1 - trainee.team}_center')
        if hoop is None:
            self._teleport(trainee, 40, 16.5)
        elif behind:
            # Deep behind the hoop line, between the hoops and the end boundary.
            pitch_length = self.state.boundaries_x[1]
            x = 55.0 if hoop.position.x > self.state.midline_x else pitch_length - 55.0
            self._teleport(trainee, x, self.state.boundaries_y[1] / 2)
        else:
            # The normal attacking side faces the midline.
            toward_midline = -1 if hoop.position.x > self.state.midline_x else 1
            self._teleport(trainee, hoop.position.x + 6.5 * toward_midline, hoop.position.y)
        self._give_ball(trainee, self.state.volleyball)
        self._baseline['score'] = self.state.score[trainee.team]
        self._set_ai('idle')
        return events

    def _check_scoring_practice(self):
        """Success once the trainee's team has scored; retried after an own goal, which leaves the volleyball to the keeper."""
        trainee = self.trainee
        if trainee is not None and self.state.score[trainee.team] > self._baseline.get('score', 0):
            return self._success()
        if self.state.volleyball is not None and self.state.volleyball.is_dead:
            return self._retry('own_goal')
        return []

    def _check_scoring_behind_practice(self):
        """Same as in front of the hoops: a goal counts from both sides."""
        return self._check_scoring_practice()

    def _setup_tackle_practice(self):
        """An opponent chaser strolls up and down near the trainee with the volleyball."""
        trainee = self.trainee
        events = self._swap_trainee_role(PlayerRole.CHASER)
        self._strip_all_balls()
        carrier = self._cpu(1 - trainee.team, PlayerRole.CHASER)
        self._park_others({carrier.id} if carrier else ())
        self._teleport(trainee, 30, 16.5)
        if carrier is not None:
            self._teleport(carrier, 34, 12)
            self._give_ball(carrier, self.state.volleyball)
            self._baseline['carrier_id'] = carrier.id
            self._set_ai('walk_waypoints', walker_id=carrier.id, waypoints=[(34, 21), (34, 12)])
        return events

    def _check_tackle_practice(self):
        """Success once the trainee tackles the carrier."""
        trainee = self.trainee
        carrier_id = self._baseline.get('carrier_id')
        if trainee is None or carrier_id is None:
            return []
        # tackling_player_ids is set by pressing the tackle action and cleared inside the
        # next game_logic.update; this tick runs before the update so it is visible.
        # A held tackle connects within the update, which leaves only the ids of that tick.
        contact_logic = self.room.game_logic.physical_contact_logic
        if carrier_id in trainee.tackling_player_ids or (
                trainee.id in contact_logic.tackling_ids and carrier_id in contact_logic.tackled_ids):
            return self._success()
        return []

    def _setup_stalled_demo(self):
        """A standing opponent carrier the trainee keeps tackling until the ball stalls."""
        trainee = self.trainee
        events = self._swap_trainee_role(PlayerRole.CHASER)
        self._strip_all_balls()
        carrier = self._cpu(1 - trainee.team, PlayerRole.CHASER)
        # only the carrier on pitch, so the trainee is the closest opponent chaser/keeper
        self._park_others({carrier.id} if carrier else ())
        self._teleport(trainee, 31.5, 16.5)
        if carrier is not None:
            self._teleport(carrier, 34, 16.5)
            self._give_ball(carrier, self.state.volleyball)
        self._set_ai('idle')
        return events

    def _check_stalled_demo(self):
        """Success once the trainee holds the volleyball; progress when the stalled countdown starts."""
        trainee = self.trainee
        volleyball = self.state.volleyball
        if trainee is None or volleyball is None:
            return []
        if trainee.has_ball == volleyball.id:
            return self._success()
        if self._phase == 0 and self.room.game_logic.volleyball_logic.stalled_volleyball_countdown() > 0:
            self._phase = 1
            return [self._progress('countdown')]
        return []

    def _setup_lineup(self, include_seekers: bool = False):
        """Both teams line up in two facing rows, ordered by position, to explain the headbands. No check, the client moves on."""
        events = self._swap_trainee_role(PlayerRole.CHASER)
        self._strip_all_balls()
        self._reset_balls_default()
        trainee = self.trainee
        self._teleport(trainee, 30, 27)
        role_order = [PlayerRole.KEEPER, PlayerRole.CHASER, PlayerRole.CHASER,
                      PlayerRole.CHASER, PlayerRole.BEATER, PlayerRole.BEATER]
        if include_seekers:
            role_order = role_order + [PlayerRole.SEEKER]
        targets = {}
        used = set()
        for team, line_x in ((trainee.team, 27.0), (1 - trainee.team, 33.0)):
            y = 5.0
            for role in role_order:
                cpu = self._seeker(team, exclude=used) if role == PlayerRole.SEEKER \
                    else self._cpu(team, role, exclude=used)
                if cpu is None:
                    continue
                used.add(cpu.id)
                if role == PlayerRole.SEEKER:
                    # The scripted AI only steers `cpu_players`, which excludes seekers,
                    # so they have to be placed directly instead of walked into the row.
                    self._teleport(cpu, line_x, y)
                else:
                    targets[cpu.id] = (line_x, y)
                y += 3.0
        self._set_ai('hold_positions', targets=targets)
        return events

    def _setup_lineup_all_positions(self):
        """The line-up used to explain all four headbands, seekers included."""
        return self._setup_lineup(include_seekers=True)

    def _setup_startup_lineup(self):
        """The line-up at the start of a match, standing still, to explain it. No check, the client moves on."""
        events = self._swap_trainee_role(PlayerRole.CHASER)
        self._strip_all_balls()
        self._reset_balls_default()
        self._line_up_for_startup()
        self.room.startup = None # only its line-up is used here
        self._set_ai('idle')
        return events

    def _line_up_for_startup(self):
        """Create the startup of the room with the default starting roles; the trainee starts in the own half."""
        roles = []
        for team in (0, 1):
            offensive = [player for player in self._cpu_players() if player.team == team and player.role == PlayerRole.CHASER][-1]
            roles.append({
                "volleyball_runner": self._cpu(team, PlayerRole.KEEPER).id,
                "dodgeball_runner": self._cpu(team, PlayerRole.BEATER).id,
                "offensive": offensive.id,
            })
        self.room.create_startup(roles, time_limit=None)

    def _setup_startup_practice(self):
        """One real startup without time limit; the trainee is a chaser choosing a position in the own half."""
        events = self._swap_trainee_role(PlayerRole.CHASER)
        self._strip_all_balls()
        self._reset_balls_default()
        self._line_up_for_startup()
        self._baseline = {'phase': None, 'ticks_running': 0}
        self._set_ai('free_play') # from "Sticks up!" on; nobody moves the computer players before
        return events

    def _check_startup_practice(self):
        """Reports each phase of the startup once; success shortly after the game has started."""
        startup = self.room.startup
        if startup.is_active:
            phase = startup.phase
            if phase == startup.REMAINING and self.trainee.id not in startup.choosing_ids:
                phase = 'position_set'
            if phase == self._baseline['phase']:
                return []
            self._baseline['phase'] = phase
            return [self._progress(phase)]
        self._baseline['ticks_running'] += 1
        if self._baseline['ticks_running'] >= STARTUP_RUN_SECONDS_REAL * Config.FPS:
            return self._success()
        return []

    def _setup_beat_practice(self):
        """The trainee is a beater holding a dodgeball, an opponent chaser strolls up and down as target."""
        events = self._swap_trainee_role(PlayerRole.BEATER)
        trainee = self.trainee
        self._strip_all_balls()
        target = self._cpu(1 - trainee.team, PlayerRole.CHASER)
        self._park_others({target.id} if target else ())
        self._teleport(trainee, 30, 16.5)
        if self.state.dodgeballs:
            self._give_ball(trainee, self.state.dodgeballs[0])
            self._baseline['dodgeball_id'] = self.state.dodgeballs[0].id
        if target is not None:
            self._teleport(target, 35, 12)
            self._baseline['target_id'] = target.id
            self._set_ai('walk_waypoints', walker_id=target.id, waypoints=[(35, 21), (35, 12)])
        return events

    def _check_beat_practice(self):
        """Success once the target is knocked out; retried when the dodgeball ends up at the pitch boundary."""
        target = self.state.get_player(self._baseline.get('target_id'))
        if target is not None and target.is_knocked_out:
            return self._success()
        dodgeball = self.state.get_ball(self._baseline.get('dodgeball_id'))
        if dodgeball is not None and self._ball_resting_at_boundary(dodgeball):
            return self._retry()
        return []

    def _setup_get_beaten(self):
        """An opponent beater comes for the trainee chaser with a dodgeball, more follow while the trainee dodges."""
        events = self._swap_trainee_role(PlayerRole.CHASER)
        trainee = self.trainee
        self._strip_all_balls()
        beater = self._cpu(1 - trainee.team, PlayerRole.BEATER)
        self._park_others({beater.id} if beater else ())
        self._teleport(trainee, 38, 16.5)
        if beater is not None:
            self._teleport(beater, 52, 16.5)
            if self.state.dodgeballs:
                self._give_ball(beater, self.state.dodgeballs[0])
            # Hold fire until the trainee is within 3 m.
            self._baseline['hunter_ids'] = [beater.id]
            self._set_ai('throw_at_trainee', beater_ids=self._baseline['hunter_ids'], trainee_id=trainee.id, throw_range=3.0)
        return events

    def _check_get_beaten(self):
        """
        Progress for every DODGE_WAVE_SECONDS_REAL of dodging, with one more beater each time, and when the
        trainee is knocked out. Success once they are back in play (touched their hoops).
        """
        trainee = self.trainee
        if trainee is None or 'hunter_ids' not in self._baseline:
            return []
        if self._phase == 0:
            if trainee.is_knocked_out:
                self._phase = 1
                self._set_ai('idle')
                return [self._progress('knocked_out')]
            # one check per game tick, none while the game is paused
            ticks = self._baseline['dodge_ticks'] = self._baseline.get('dodge_ticks', 0) + 1
            wave_ticks = round(DODGE_WAVE_SECONDS_REAL * Config.FPS)
            if ticks % wave_ticks == 0:
                events = self._add_dodge_wave()
                detail = f'dodged_{ticks // wave_ticks}' if events is not None else 'dodged_all'
                return (events or []) + [self._progress(detail)]
        elif not trainee.is_knocked_out:
            return self._success()
        return []

    def _setup_keeper_immunity_demo(self):
        """Two opponent beaters throw at the trainee keeper, who is immune in their zone. No check, the client moves on."""
        events = self._swap_trainee_role(PlayerRole.KEEPER)
        trainee = self.trainee
        self._strip_all_balls()
        opponent_team = 1 - trainee.team
        beater_1 = self._cpu(opponent_team, PlayerRole.BEATER)
        beater_2 = self._cpu(opponent_team, PlayerRole.BEATER, exclude={beater_1.id} if beater_1 else set())
        beaters = [b for b in (beater_1, beater_2) if b is not None]
        self._park_others({b.id for b in beaters})
        pitch_width = self.state.boundaries_y[1]
        # Deep inside the own keeper zone, with the beaters posted just outside it.
        if trainee.team == self.state.team_0:
            zone_x, outside_x = self.state.keeper_zone_x_0, self.state.keeper_zone_x_0 + 2.5
        else:
            zone_x, outside_x = self.state.keeper_zone_x_1, self.state.keeper_zone_x_1 - 2.5
        self._teleport(trainee, (zone_x + self.state.hoops[f'hoop_{trainee.team}_center'].position.x) / 2, pitch_width / 2)
        for index, beater in enumerate(beaters):
            self._teleport(beater, outside_x, pitch_width / 2 + (2 if index else -2))
            if index < len(self.state.dodgeballs):
                self._give_ball(beater, self.state.dodgeballs[index])
        self._set_ai('barrage_trainee', beater_ids=[b.id for b in beaters], trainee_id=trainee.id)
        return events

    def _setup_goal_restart_demo(self):
        """An opponent chaser scores on the trainee keeper's hoops, the keeper then restarts with the dead volleyball."""
        events = self._swap_trainee_role(PlayerRole.KEEPER)
        trainee = self.trainee
        self._strip_all_balls()
        scorer = self._cpu(1 - trainee.team, PlayerRole.CHASER)
        self._park_others({scorer.id} if scorer else ())
        # Too far off to save the goal, even running at once.
        self._teleport(trainee, 4, 28)
        if scorer is not None:
            self._teleport(scorer, 26, 16.5)
            self._give_ball(scorer, self.state.volleyball)
            self._set_ai('score_and_restart', scorer_id=scorer.id, hoop_team=trainee.team)
        self._baseline['opponent_score'] = self.state.score[1 - trainee.team]
        return events

    def _check_goal_restart_demo(self):
        """Progress at the goal, success once the trainee has made the volleyball alive while holding it."""
        trainee = self.trainee
        volleyball = self.state.volleyball
        if trainee is None or volleyball is None:
            return []
        if self._phase == 0:
            if self.state.score[1 - trainee.team] > self._baseline.get('opponent_score', 0):
                self._phase = 1
                self._set_ai('idle')
                return [self._progress('goal_scored')]
        elif volleyball.holder_id == trainee.id and not volleyball.is_dead:
            return self._success()
        return []

    def _setup_protected_keeper_demo(self):
        """The trainee keeper holds the volleyball in their zone while an opponent chaser keeps tackling."""
        events = self._swap_trainee_role(PlayerRole.KEEPER)
        trainee = self.trainee
        self._strip_all_balls()
        presser = self._cpu(1 - trainee.team, PlayerRole.CHASER)
        receiver = self._cpu(trainee.team, PlayerRole.CHASER)
        self._park_others({p.id for p in (presser, receiver) if p is not None})
        # forward = toward the midline, away from the own hoops
        forward = 1 if trainee.team == self.state.team_0 else -1
        zone_x = self.state.keeper_zone_x_0 if trainee.team == self.state.team_0 else self.state.keeper_zone_x_1
        center_y = self.state.boundaries_y[1] / 2
        # Deep in the zone and off the hoop line. The presser comes from the touchline,
        # the receiver waits on the far side, so the pass does not run through the presser.
        self._teleport(trainee, zone_x - forward * 3.0, center_y + 5.5)
        self._give_ball(trainee, self.state.volleyball) # first possession of the drive: protected
        home = (zone_x + forward * 4.0, center_y - 3.0)
        if presser is not None:
            self._teleport(presser, zone_x - forward * 3.0, center_y + 10.0)
            self._baseline['presser_id'] = presser.id
        if receiver is not None:
            self._teleport(receiver, *home)
            self._baseline['receiver_id'] = receiver.id
        self._set_ai('press_keeper', presser_id=presser.id if presser else None,
                     receiver_id=receiver.id if receiver else None, trainee_id=trainee.id, home=home)
        return events

    def _check_protected_keeper_demo(self):
        """
        Success once the teammate has caught the trainee's pass, progress when the presser touches the
        protected trainee; retried when the opponents get the volleyball or it goes out of play.
        """
        trainee = self.trainee
        volleyball = self.state.volleyball
        if trainee is None or volleyball is None:
            return []
        holder = self.state.get_player(volleyball.holder_id) if volleyball.holder_id is not None else None
        if holder is not None and holder.id == self._baseline.get('receiver_id'):
            return self._success()
        if (holder is not None and holder.team != trainee.team) or self._volleyball_out_of_play():
            return self._retry()
        if (self._phase == 0 and self._baseline.get('presser_id') in trainee.in_contact_player_ids
                and self.state.is_protected_keeper(trainee)):
            self._phase = 1
            return [self._progress('tackle_blocked')]
        return []

    def _setup_flag_catch_intro(self):
        """The scene of the flag catch practice while it is explained: the flag cannot be caught yet. No check, the client moves on."""
        events = self._setup_flag_catch_practice()
        if self.state.flag_runner is not None:
            self.state.flag_runner.catch_probability = 0.0
        return events

    def _setup_flag_catch_practice(self):
        """Hand the trainee their own seeker and let them run the flag runner down.

        Control is switched onto the seeker entity rather than swapping roles:
        seekers live outside `cpu_player_ids`, so `_swap_trainee_role` would strand
        the ex-seeker as a stray chaser that `_park_others` never benches again.

        `start_scenario` forces the flag seeker phase on for this scenario, and
        `_common_reset` has just made the flag uncatchable — the odds are raised to
        the tutorial value below so the demo resolves in a few attempts.
        """
        trainee = self.trainee
        flag_runner = self.state.flag_runner
        if trainee is None or flag_runner is None:
            return []
        seeker = self._seeker(trainee.team)
        if seeker is None:
            return []

        self._strip_all_balls()
        self._park_others()
        pitch_length = self.state.boundaries_x[1]
        center_y = self.state.boundaries_y[1] / 2

        # Park the trainee's own player on their half: control returns to it once
        # the flag is caught, so it must be somewhere sensible to reappear.
        self._teleport(trainee, self.state.midline_x - 12.0, center_y)
        player_switch.apply_switch(self.room, self.room.creator_player_id, trainee.id, seeker.id)

        # The opposing seeker has no AI in the tutorial, but it is on pitch now and
        # would both clutter the shot and be eligible to catch the runner itself.
        other_seeker = self._seeker(1 - seeker.team)
        if other_seeker is not None:
            self._teleport(other_seeker, pitch_length - 3.0, 2.0)

        flag_runner.position = Vector2(self.state.midline_x, center_y)
        flag_runner.velocity = Vector2(0, 0)
        flag_runner.direction = Vector2(0, 0)
        flag_runner.catch_probability = Config.TUTORIAL_FLAG_RUNNER_CATCH_PROBABILITY
        flag_runner.interaction_time_threshold = Config.TUTORIAL_FLAG_RUNNER_INTERACTION_TIME_THRESHOLD
        # Far enough that the runner is not already being touched while the first
        # two bubbles are still being read.
        self._teleport(seeker, self.state.midline_x - 7.0, center_y)

        self._baseline['seeker_id'] = seeker.id
        self._baseline['score'] = self.state.score[seeker.team]
        self._set_ai('idle')
        return []

    def _check_flag_catch_practice(self):
        """Success once the flag is caught; control then goes back to the trainee's own player."""
        seeker = self.state.get_player(self._baseline.get('seeker_id'))
        if seeker is None:
            return []
        # resolve_flag_catch is the only thing that can move the score here (all balls
        # were stripped), and it awards 3 points to the catching team.
        if self.state.score[seeker.team] <= self._baseline.get('score', 0):
            return []
        self._reset_match_end_state()
        # Take the phase back off pitch: it stops a second catch from firing
        # (and freezing the game again) while the success bubble is up.
        self.flag_seeker_phase_override = False
        # ...which would leave the trainee steering an entity that is no longer
        # drawn, so give them their own player back first.
        self._restore_trainee_control()
        return self._success()

    def _setup_delay_demo(self):
        """The trainee holds the volleyball in their own half with nobody near, so the delay-of-game timer runs."""
        events = self._swap_trainee_role(PlayerRole.CHASER)
        trainee = self.trainee
        self._strip_all_balls()
        # Park everyone far away so opponent-proximity exemptions cannot cancel the timer.
        self._park_others()
        # Spawn east of the own hoops (x=13.5): a chaser walking toward the midline
        # must never enter the own-hoop blockage band or they get stuck.
        self._teleport(trainee, 17, 16.5)
        self._give_ball(trainee, self.state.volleyball)
        self._set_ai('idle')
        return events

    def _check_delay_demo(self):
        """
        Progress when a quarter of the delay-of-game limit has run, then success once the trainee is
        past the midline. Conceding the penalty also completes it, with outcome 'turnover'.
        """
        trainee = self.trainee
        volleyball = self.state.volleyball
        if trainee is None or volleyball is None:
            return []
        # The trainee may dawdle long enough to actually concede the penalty:
        # the volleyball is then turned over to an opponent and cannot be
        # recovered, so end the step with the turnover message instead.
        if self._delay_turnover_conceded(trainee, volleyball):
            return self._success(outcome='turnover')
        if self._phase == 0:
            limit = self.state.delay_of_game_time_limit or 15
            if volleyball.delay_of_game_timer > limit * 0.25:
                self._phase = 1
                return [self._progress('delay_ticking')]
        elif trainee.position.x > self.state.midline_x:
            return self._success()
        return []

    def _delay_turnover_conceded(self, trainee: Player, volleyball: VolleyBall) -> bool:
        """True once a delay-of-game penalty has handed the volleyball to the opponents."""
        warnings = self.state.delay_of_game_warnings.get(trainee.team, 0)
        if warnings <= self.state.max_delay_of_game_warnings:
            return False  # no penalty issued yet, only warnings
        if volleyball.turnover_to_player is not None:
            receiver = self.state.get_player(volleyball.turnover_to_player)
            return receiver is not None and receiver.team != trainee.team
        # The designated opponent may already have collected the ball.
        holder = self.state.get_player(volleyball.holder_id) if volleyball.holder_id else None
        return holder is not None and holder.team != trainee.team

    def _setup_reset_demo(self):
        """The trainee carries the volleyball in the opponents' half: one reset is legal, the second is not."""
        events = self._swap_trainee_role(PlayerRole.CHASER)
        trainee = self.trainee
        self._strip_all_balls()
        self._park_others()
        forward = 1 if trainee.team == self.state.team_0 else -1
        self._teleport(trainee, self.state.midline_x + forward * 4.0, self.state.boundaries_y[1] / 2)
        self._give_ball(trainee, self.state.volleyball)
        self._baseline['score'] = list(self.state.score)
        self._set_ai('idle')
        return events

    def _check_reset_demo(self):
        """Progress at the first reset, success at the second; retried after a goal or a ball out of play."""
        trainee = self.trainee
        volleyball = self.state.volleyball
        if trainee is None or volleyball is None:
            return []
        drive = volleyball.drive
        if drive.team == trainee.team and drive.resets >= 2:
            return self._success() # illegal reset: the volleyball is turned over
        if self.state.score != self._baseline.get('score') or self._volleyball_out_of_play():
            return self._retry()
        if self._phase == 0 and drive.team == trainee.team and drive.resets == 1:
            self._phase = 1
            return [self._progress('reset_used')]
        return []

    def _setup_oob_demo(self):
        """The trainee holds the volleyball 4 m from a sideline and is asked to bring it out of bounds."""
        events = self._swap_trainee_role(PlayerRole.CHASER)
        trainee = self.trainee
        self._strip_all_balls()
        self._park_others()
        self._teleport(trainee, 30, 4)
        self._give_ball(trainee, self.state.volleyball)
        self._set_ai('idle')
        return events

    def _check_oob_demo(self):
        """Success once a player is assigned to inbound the volleyball."""
        volleyball = self.state.volleyball
        if volleyball is not None and volleyball.inbounder is not None:
            return self._success()
        return []

    def _setup_third_dodgeball_demo(self):
        """Both enemy dodgeballs held, the third free and ours — then they grab for it anyway."""
        events = self._swap_trainee_role(PlayerRole.BEATER)
        trainee = self.trainee
        self._strip_all_balls()
        opponent_team = 1 - trainee.team
        cheater = self._cpu(opponent_team, PlayerRole.BEATER)
        partner = self._cpu(opponent_team, PlayerRole.BEATER, exclude={cheater.id} if cheater else set())
        active = {b.id for b in (cheater, partner) if b is not None}
        self._park_others(active)
        # The free dodgeball is legally the trainee's, and collecting it would end the situation
        # before the foul: they start so far away that the cheater always gets there first.
        self._teleport(trainee, 1, 31)
        if cheater is not None:
            self._teleport(cheater, 34, 8)
            if len(self.state.dodgeballs) > 0:
                self._give_ball(cheater, self.state.dodgeballs[0])
            self._baseline['cheater_id'] = cheater.id
        if partner is not None:
            self._teleport(partner, 42, 20)
            if len(self.state.dodgeballs) > 1:
                self._give_ball(partner, self.state.dodgeballs[1])
        if len(self.state.dodgeballs) > 2:
            self._free_ball(self.state.dodgeballs[2], 34.8, 20.8)
        if cheater is not None:
            self._set_ai('third_dodgeball_cheat', cheater_id=cheater.id)
        else:
            self._set_ai('idle')
        return events

    def _check_third_dodgeball_demo(self):
        """
        Progress when the cheating beater has thrown their dodgeball away, success once they are sent
        back to their hoops; retried if the third-dodgeball situation ends before the foul.
        """
        cheater = self.state.get_player(self._baseline.get('cheater_id'))
        if cheater is None:
            return []
        # The interference penalty sends the offender back to their hoops.
        if cheater.is_knocked_out:
            return self._success()
        if self._phase == 0:
            if not cheater.has_ball:
                self._phase = 1
                return [self._progress('ball_dumped')]
        elif self.state.third_dodgeball is None:
            # Somebody (most likely the trainee) collected the free dodgeball,
            # which legally ends the third-dodgeball situation — stage it again.
            return self._retry()
        return []

    def _stage_claim(self, trainee_x: float, beater_spots: tuple, third_spot: tuple) -> tuple:
        """Trainee as an empty-handed beater, both enemy beaters loaded, the third dodgeball free.

        Returns the two enemy beaters (either may be None). They are placed before
        being armed: a held ball keeps its offset to the holder, so arming first
        would leave the ball (and later the throw) at their old spot. The
        third-dodgeball assignment is left to game logic on the next update.
        """
        trainee = self.trainee
        self._strip_all_balls()
        opponent_team = 1 - trainee.team
        first = self._cpu(opponent_team, PlayerRole.BEATER)
        second = self._cpu(opponent_team, PlayerRole.BEATER, exclude={first.id} if first else set())
        self._park_others({b.id for b in (first, second) if b is not None})
        self._teleport(trainee, trainee_x, 16.5)
        for beater, spot, dodgeball in zip((first, second), beater_spots, self.state.dodgeballs[:2]):
            if beater is not None:
                self._teleport(beater, *spot)
                self._give_ball(beater, dodgeball)
        if len(self.state.dodgeballs) > 2:
            self._free_ball(self.state.dodgeballs[2], *third_spot)
        return first, second

    def _setup_claim_practice(self):
        """Controls: press claim and let the beater run to the third dodgeball."""
        events = self._swap_trainee_role(PlayerRole.BEATER)
        spots = ((46, 6), (46, 27))
        first, second = self._stage_claim(trainee_x=16, beater_spots=spots, third_spot=(36, 16.5))
        targets = {beater.id: spot for beater, spot in zip((first, second), spots) if beater is not None}
        self._set_ai('hold_positions', targets=targets)
        return events

    def _setup_claim_rules_demo(self):
        """Rules: one enemy beater blocks the path, the other throws at the claiming trainee."""
        events = self._swap_trainee_role(PlayerRole.BEATER)
        blocker_post = (28, 16.5)
        blocker, thrower = self._stage_claim(
            trainee_x=14, beater_spots=(blocker_post, (34, 18.5)), third_spot=(40, 16.5))
        self._set_ai(
            'claim_challenge',
            blocker_id=blocker.id if blocker else None,
            blocker_post=blocker_post,
            thrower_id=thrower.id if thrower else None,
            trainee_id=self.trainee.id,
        )
        return events

    def _check_claim(self):
        """
        Progress when the claim starts, success once the trainee holds the dodgeball. Retried when they
        walk there without claiming or are knocked out.
        """
        trainee = self.trainee
        if trainee is None:
            return []
        if trainee.is_knocked_out:
            return self._retry('knocked_out')
        if trainee.is_claiming and not self._baseline.get('claimed'):
            self._baseline['claimed'] = True
            return [self._progress('claiming')]
        if trainee.has_ball:
            if self._baseline.get('claimed'):
                return self._success()
            return self._retry('walked')
        return []

    def _check_claim_practice(self):
        """See _check_claim."""
        return self._check_claim()

    def _check_claim_rules_demo(self):
        """See _check_claim."""
        return self._check_claim()

    def _setup_free_play(self):
        """A normal match against the regular computer players, with a fresh clock but the current score. Nothing to complete."""
        events = self._swap_trainee_role(PlayerRole.CHASER)
        trainee = self.trainee
        self._strip_all_balls()
        self._reset_balls_default()
        # Free play hands the phase back to the game clock (override None), but the
        # tutorial's clock is long past both floor times by now, so the flag runner
        # and seekers would pop in the moment free play starts. Restart the match
        # clock and send them back to their kick-off spots so they arrive on cue.
        self.state.game_time = 0.0
        self.state.flag_runner_on_pitch = False
        self.state.seeker_on_pitch = False
        self._reset_flag_seeker_positions()
        pitch_length = self.state.boundaries_x[1]
        self._teleport(trainee, 8, 16.5)
        offsets = {0: 0, 1: 0}
        for player in self._cpu_players():
            index = offsets[player.team]
            offsets[player.team] += 1
            x = 6 + index * 2.0
            if player.team != trainee.team:
                x = pitch_length - x
            self._teleport(player, x, 8 + (index % 6) * 3.5)
        self._set_ai('free_play')
        self.scenario = None
        return events
