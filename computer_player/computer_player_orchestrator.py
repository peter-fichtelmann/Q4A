"""
The computer player used in games: builds all strategies, moves and shared calculators once and runs
them in a fixed order every computer player step (`ComputerPlayerOrchestrator.make_move`).
"""
from collections import deque
from dataclasses import dataclass
import logging
import random
from typing import Deque, Dict, List, Optional, Set, Tuple

from core.entities import PlayerRole, Vector2
from core.game_logic.game_logic import GameLogic
from computer_player.computer_player import ComputerPlayer
from computer_player.base_strategy import BaseStrategy, DefenceView, PossessionEvents, StepContext, TeamRoster
from computer_player.diamond_attack import DiamondAttackBeater, DiamondAttackChaserKeeper
from computer_player.hoop_defence import HoopDefenceBeater, HoopDefenceChaserKeeper
from computer_player.box_defence import BoxDefenceChaserKeeper
from computer_player.high_guard import HighGuardBeater, HighGuardChaserKeeper, HighGuardConditions
from computer_player.dodgeball_assigner import DodgeballAssigner
from computer_player.dodgeball_pass_fetch import DodgeballPassFetch
from computer_player.seeker_director import SeekerDirector
from computer_player.dodgeball_dodger import DodgeballDodger
from computer_player.cherry_picker import CherryPicker
from computer_player.beater_seeker_focus import BeaterSeekerFocus
from computer_player.volleyball_possession_calculator import VolleyballPossession, VolleyballPossessionCalculator
from computer_player.moves.move import Move, MoveStatus
from computer_player.moves.volleyball_shift import VolleyballShift
from computer_player.moves.volleyball_drive import VolleyballDrive
from computer_player.moves.volleyball_shift_drive import VolleyballShiftDrive
from computer_player.moves.volleyball_crossing import VolleyballCrossing
from computer_player.moves.volleyball_crossing_drive import VolleyballCrossingDrive
from computer_player.moves.volleyball_block import VolleyballBlock
from computer_player.moves.volleyball_block_drive import VolleyballBlockDrive
from computer_player.moves.beater_get_control import BeaterGetControl
from computer_player.moves.beater_cherry_pick_claim import BeaterCherryPickClaim
from computer_player.moves.beater_ready_go import BeaterReadyGo
from computer_player.moves.beater_unloaded_attack import BeaterUnloadedAttack
from computer_player.computer_player_utility.move_around_hoop_blockage import MoveAroundHoopBlockage
from computer_player.computer_player_utility.boundary_brake import BoundaryBrake
from computer_player.computer_player_utility.interception_calculator import InterceptionCalculator
from computer_player.computer_player_utility.action_evaluator import ActionEvaluator
from computer_player.computer_player_utility.computer_player_utility import BeaterThrowDecider, ChargedThrow, PassEvaluator, ScoreAttempter
from computer_player.skill import LevelSpec, TeamSkill, build_team_skills


@dataclass
class MoveSpec:
    """A registered move type with its sampling configuration."""
    move_class: type
    start_probability_per_second: float # probability that the move is tried within one game second
    cooldown: float # game seconds after a move ended before the same team may start it again
    params: dict # passed to move_class.try_start


@dataclass
class DefenceCall:
    """The defence tactic last announced to the defending team."""
    number: int # counts the announcements
    team: int
    tactic: str # one of DEFENCE_TACTICS


@dataclass
class MoveRequest:
    """A move a human asked for that has not started yet."""
    name: str
    deadline: Optional[float] = None # game time after which it is dropped, set at the first computer player step


class ComputerPlayerOrchestrator(ComputerPlayer):
    """
    Top-level CPU controller that holds the strings.

    Every step it
        1. asks the VolleyballPossessionCalculator which team possesses the volleyball (attack) and derives
           events (goal, turnover) of the actual possession, which select hoop or box defence for the new defenders,
        2. ends moves whose stop criteria are met and samples new moves for the attack and defence team,
        3. for all CPU players that no move controls: lets a loaded beater pass to its unloaded teammate (or
           back to the own hoops) and fetch a free dodgeball (DodgeballPassFetch, also from beater tactics before
           their throw), sends beaters to free dodgeballs (DodgeballAssigner),
           starts or ends the high guard of the defence (`_update_high_guard`),
           runs the base strategies (chasers+keeper and beaters, for defence and attack; BeaterSeekerFocus for the
           beaters with a seeker focus), and sends the contester of a loose volleyball and the defenders that can
           intercept a pass or shot after it,
        4. runs the moves for their players, and the seeker director,
        5. keeps the input of players charging a throw (only with `hold_input_while_charging`),
        6. brakes chasers/keepers at the pitch boundary before they carry a live volleyball over it (BoundaryBrake),
        7. lets CPU players about to be hit by a dodgeball sidestep it.
    A later part overwrites the direction an earlier one gave a player.

    Skill levels: each team has a TeamSkill (`skills`, from `skill_levels` and `skill_kwargs`) that the deciding
    components look up by the team of the acting player: decision noise, reaction time, dodge probability,
    aim error, anticipation, and in defence the late view of the volleyball (`_defence_view`), missed tackles and
    beats and imprecise hoop guarding. The volleyball possession (which team attacks) is shared by both teams and
    never gets noise. `set_skill` changes a team's level during the game.

    Humans: `set_defence_tactic` replaces the draws of the defence by a team's own choice (a chosen high guard does not
    wait for its conditions), `set_seeker_tactic` the draw of the seeker phase (BeaterSeekerFocus), and
    `request_move` starts an attack move as soon as it is possible at all, without its chance, cooldown and most
    of its start conditions. `defence_call` and `tactics_state` tell what to show to the humans of a team.
    """
    MOVE_CLASSES: Dict[str, type] = {
        VolleyballShift.name: VolleyballShift,
        VolleyballDrive.name: VolleyballDrive,
        VolleyballShiftDrive.name: VolleyballShiftDrive,
        VolleyballCrossing.name: VolleyballCrossing,
        VolleyballCrossingDrive.name: VolleyballCrossingDrive,
        VolleyballBlock.name: VolleyballBlock,
        VolleyballBlockDrive.name: VolleyballBlockDrive,
        BeaterGetControl.name: BeaterGetControl,
        BeaterCherryPickClaim.name: BeaterCherryPickClaim,
        BeaterReadyGo.name: BeaterReadyGo,
        BeaterUnloadedAttack.name: BeaterUnloadedAttack,
    }

    HIGH_GUARD = 'high_guard'
    DEFENCE_TACTICS = ('hoop', 'box', HIGH_GUARD)
    # Moves humans can request, in the order they are offered; only those in the config's `moves`
    REQUESTABLE_MOVES = (
        VolleyballShiftDrive.name, VolleyballCrossingDrive.name, VolleyballBlockDrive.name, VolleyballDrive.name,
        BeaterGetControl.name, BeaterCherryPickClaim.name, BeaterReadyGo.name, BeaterUnloadedAttack.name,
    )

    def __init__(self,
                 game_logic: GameLogic,
                 move_buffer_factor_x: float = 1.2, # MoveAroundHoopBlockage: the hoop blockage zone is widened by this factor
                 move_buffer_factor_y: float = 1.2,
                 diamond_attack_kwargs: Optional[Dict] = None, # 'chaser_keeper' and 'beater'
                 hoop_defence_kwargs: Optional[Dict] = None, # 'chaser_keeper' and 'beater' (whose weights have no defaults)
                 box_defence_kwargs: Optional[Dict] = None, # 'chaser_keeper'
                 box_defence_probability: float = 0.5, # chance of the box instead of the hoop defence each time a team starts defending
                 high_guard_probability: float = 0.0, # chance that a team may play the high guard in a defence, drawn each time it starts defending
                 high_guard_kwargs: Optional[Dict] = None, # 'conditions', 'chaser_keeper' and 'beater' (its other parameters are those of hoop_defence_kwargs)
                 scoring_kwargs: Optional[Dict] = None,
                 passing_kwargs: Optional[Dict] = None,
                 possession_kwargs: Optional[Dict] = None,
                 dodge_kwargs: Optional[Dict] = None,
                 cherry_pick_kwargs: Optional[Dict] = None,
                 bludger_control_kwargs: Optional[Dict] = None, # BeaterThrowDecider: 'keep_last_dodgeball', 'last_dodgeball_threat_distance'
                 beater_throw_kwargs: Optional[Dict] = None, # BeaterThrowDecider: 'teammate_block_margin'
                 dodgeball_assigner_kwargs: Optional[Dict] = None,
                 dodgeball_pass_fetch_kwargs: Optional[Dict] = None, # DodgeballPassFetch; None: off
                 seeker_kwargs: Optional[Dict] = None,
                 beater_seeker_focus_kwargs: Optional[Dict] = None,
                 intercept_margin: Optional[float] = None, # game seconds, see `_steer_interceptors`; None: only the fastest player and the contester go for a loose volleyball
                 volleyball_boundary_margin: Optional[float] = None, # m to the boundary line, see `_brake_at_boundary`; None: no braking
                 hold_input_while_charging: bool = False, # a CPU player charging a throw keeps the stick input it had when the charge started (the decision to throw assumes it)
                 charged_throw_kwargs: Optional[Dict] = None, # charged throws: 'unaware_ticks' (InterceptionCalculator.charge_unaware_ticks)
                 action_evaluator_kwargs: Optional[Dict] = None, # ActionEvaluator, decision_model 'rules' (default) or 'value'
                 moves: Optional[Dict[str, Dict]] = None, # name in MOVE_CLASSES -> 'start_probability_per_second', 'cooldown' and the parameters of the move; None: no moves
                 move_request_kwargs: Optional[Dict] = None, # moves requested by humans: 'timeout' and 'pass_patience' (game seconds), 'duration_factor'
                 skill_levels: Optional[List[LevelSpec]] = None, # level of team 0 and team 1: a name of skill_kwargs['levels'] or a dict of level fields over 'high'; None: 'high' for both
                 skill_kwargs: Optional[Dict] = None, # TeamSkill: 'levels', 'decision_noise', 'noise_hold_time'
                 beater_throw_threshold_volleyball_holder: float = 5, # m
                 beater_throw_threshold_loaded_beater: float = 4, # m
                 computer_player_log_level: int = logging.INFO,
                 logger_name: str = "computer_player"
                 ):
        """
        Build the possession calculator, base strategies and move registry once.

        Each `*_kwargs` dict holds the constructor parameters of the class it is named after (None: the defaults
        of that class). The values used in games are in `Config.COMPUTER_PLAYER_KWARGS`.
        """
        super().__init__(game_logic, computer_player_log_level=computer_player_log_level, logger_name=logger_name)
        diamond_attack_kwargs = diamond_attack_kwargs or {}
        hoop_defence_kwargs = hoop_defence_kwargs or {}
        box_defence_kwargs = box_defence_kwargs or {}
        state = self.logic.state
        self.skills: Dict[int, TeamSkill] = build_team_skills(skill_levels, skill_kwargs)

        volleyball_radius = state.volleyball.radius if state.volleyball is not None else 0
        # per team, around the team's own hoops
        move_around_hoop_blockages = {
            team: MoveAroundHoopBlockage(
                defence_hoops=[hoop for hoop in state.hoops.values() if (hoop.team == 0) == (team == 0)],
                move_buffer_factor_x=move_buffer_factor_x,
                move_buffer_factor_y=move_buffer_factor_y,
                volleyball_radius=volleyball_radius,
                logger=self.logger
            )
            for team in (0, 1)
        }
        self.rosters = {team: TeamRoster.build(state, team) for team in (0, 1)}
        self.interception_calculator = InterceptionCalculator(
            logic=self.logic, charge_unaware_ticks=(charged_throw_kwargs or {}).get('unaware_ticks'))
        self.possession_calculator = VolleyballPossessionCalculator(self.logic, self.interception_calculator, **(possession_kwargs or {}))
        self.beater_throw_decider = beater_throw_decider = BeaterThrowDecider(
            throw_threshold_volleyball_holder=beater_throw_threshold_volleyball_holder,
            throw_threshold_loaded_beater=beater_throw_threshold_loaded_beater,
            state=state,
            skills=self.skills,
            **(bludger_control_kwargs or {}),
            **(beater_throw_kwargs or {})
        )
        self.score_attempter = ScoreAttempter(
            self.interception_calculator,
            self.logic.process_action_logic,
            skills=self.skills,
            logger=self.logger,
            **(scoring_kwargs or {})
        )
        self.pass_evaluator = PassEvaluator(self.interception_calculator, skills=self.skills, **(passing_kwargs or {}))
        self.dodgeball_assigner = DodgeballAssigner(self.logic, self.interception_calculator, logger=self.logger, **(dodgeball_assigner_kwargs or {}))

        # base strategies
        self.diamond_attack_chaser_keeper = DiamondAttackChaserKeeper(
            self.logic, move_around_hoop_blockages, self.score_attempter, self.pass_evaluator,
            skills=self.skills, logger=self.logger, **diamond_attack_kwargs.get('chaser_keeper', {})
        )
        chaser_keeper_kwargs = diamond_attack_kwargs.get('chaser_keeper', {})
        self.action_evaluator = ActionEvaluator(
            self.logic, self.interception_calculator, self.score_attempter, self.pass_evaluator,
            passing_squared_max_distance=chaser_keeper_kwargs.get('passing_squared_max_distance', self.diamond_attack_chaser_keeper.passing_squared_max_distance),
            passing_threshold=chaser_keeper_kwargs.get('passing_threshold', self.diamond_attack_chaser_keeper.passing_threshold),
            profile_call=self._profile_call,
            logger=self.logger,
            **(action_evaluator_kwargs or {})
        )
        self.diamond_attack_chaser_keeper.action_evaluator = self.action_evaluator
        self.diamond_attack_beater = DiamondAttackBeater(
            self.logic, beater_throw_decider, logger=self.logger, **diamond_attack_kwargs.get('beater', {})
        )
        self.hoop_defence_chaser_keeper = HoopDefenceChaserKeeper(
            self.logic, move_around_hoop_blockages, skills=self.skills, logger=self.logger, **hoop_defence_kwargs.get('chaser_keeper', {})
        )
        self.hoop_defence_beater = HoopDefenceBeater(
            self.logic, beater_throw_decider, logger=self.logger, **hoop_defence_kwargs.get('beater', {})
        )
        cherry_picker = CherryPicker(self.logic, beater_throw_decider, skills=self.skills, logger=self.logger, **(cherry_pick_kwargs or {}))
        self.diamond_attack_beater.cherry_picker = cherry_picker
        self.hoop_defence_beater.cherry_picker = cherry_picker
        self.box_defence_chaser_keeper = BoxDefenceChaserKeeper(
            self.logic, move_around_hoop_blockages, skills=self.skills, logger=self.logger, **box_defence_kwargs.get('chaser_keeper', {})
        )
        high_guard_kwargs = high_guard_kwargs or {}
        self.high_guard_chaser_keeper = HighGuardChaserKeeper(
            self.logic, move_around_hoop_blockages, skills=self.skills, logger=self.logger, **high_guard_kwargs.get('chaser_keeper', {})
        )
        self.high_guard_beater = HighGuardBeater(
            self.logic, beater_throw_decider, self.skills, logger=self.logger,
            **hoop_defence_kwargs.get('beater', {}), **high_guard_kwargs.get('beater', {})
        )
        self.high_guard_conditions = HighGuardConditions(self.logic, beater_throw_decider, **high_guard_kwargs.get('conditions', {}))
        self.high_guard_probability = high_guard_probability
        self.high_guard_allowed: Dict[int, bool] = {0: False, 1: False} # drawn, or chosen by humans, for the current defence of the team
        self.high_guard_teams: Set[int] = set() # teams whose high guard is active
        self.attack_strategies = [self.diamond_attack_chaser_keeper, self.diamond_attack_beater]
        # the chaser/keeper defence strategy is chosen each time a team starts defending
        self.box_defence_probability = box_defence_probability
        self.intercept_margin = intercept_margin
        self.boundary_brake = None if volleyball_boundary_margin is None else BoundaryBrake(state, volleyball_boundary_margin)
        self.hold_input_while_charging = hold_input_while_charging
        self.logic.process_action_logic.throw_reaimer = ChargedThrow.reaim # the charged throws of this class are aimed again at the release
        self._charge_directions: Dict[str, Vector2] = {} # player id -> stick input at the start of its throw charge
        self.defence_chaser_keeper_strategies: Dict[int, BaseStrategy] = {}
        self.defence_choices: Dict[int, Optional[str]] = {0: None, 1: None} # tactic chosen by the humans of a team, None: drawn
        self.defence_call: Optional[DefenceCall] = None
        self.seeker_director = SeekerDirector(state, **(seeker_kwargs or {}))
        self.beater_seeker_focus = BeaterSeekerFocus(self.logic, beater_throw_decider, logger=self.logger, **(beater_seeker_focus_kwargs or {}))
        self.dodgeball_dodger = DodgeballDodger(self.logic, skills=self.skills, logger=self.logger, **(dodge_kwargs or {}))
        self.dodgeball_pass_fetch = None if dodgeball_pass_fetch_kwargs is None else DodgeballPassFetch(
            self.logic, self.interception_calculator, beater_throw_decider, self.dodgeball_assigner, self.beater_seeker_focus,
            logger=self.logger, **dodgeball_pass_fetch_kwargs
        )

        # moves
        self.move_specs: List[MoveSpec] = []
        for move_name, move_kwargs in (moves or {}).items():
            move_kwargs = dict(move_kwargs)
            self.move_specs.append(MoveSpec(
                move_class=self.MOVE_CLASSES[move_name],
                start_probability_per_second=move_kwargs.pop('start_probability_per_second', 0.0),
                cooldown=move_kwargs.pop('cooldown', 0.0),
                params=move_kwargs,
            ))
        self.active_moves: List[Move] = []
        self._move_cooldown_until: Dict[Tuple[str, int], float] = {}
        move_request_kwargs = move_request_kwargs or {}
        self.move_request_timeout = move_request_kwargs.get('timeout', 4.0)
        self.move_request_duration_factor = move_request_kwargs.get('duration_factor', 2.0)
        self.move_request_pass_patience = move_request_kwargs.get('pass_patience', 3.0)
        self.move_requests: Dict[int, MoveRequest] = {} # team -> its waiting request
        self.move_around_hoop_blockages = move_around_hoop_blockages

        # (game time, volleyball as seen then) of the last steps, oldest first, for the late defence of skill levels
        self._view_history: Deque[Tuple[float, DefenceView]] = deque()

        # possession tracking for events
        self.game_time = 0.0 # accumulated dt of the computer player steps
        self._previous_possession_team: Optional[int] = None # actual possession, not the prediction for a loose volleyball
        self._previous_score: List[int] = list(state.score)

    def set_skill(self, team: int, level: LevelSpec) -> None:
        """Change the skill level of `team`'s computer players (a level name or a dict of level fields over 'high')."""
        self.skills[team].set_level(level)
        self.logger.info("CPU skill: team=%s level=%s", team, level)

    def set_defence_tactic(self, team: int, tactic: str) -> bool:
        """
        Choose the defence of `team` (one of DEFENCE_TACTICS) from now on. A defence that is already played changes at
        once; the high guard starts in the next step.
        """
        if tactic not in self.DEFENCE_TACTICS:
            return False
        self.defence_choices[team] = tactic
        self.high_guard_allowed[team] = tactic == self.HIGH_GUARD
        if tactic != self.HIGH_GUARD:
            self.high_guard_teams.discard(team)
        if self._defence_tactic(team) not in (None, tactic):
            strategy = self._defence_strategy(tactic)
            strategy.reset(team)
            self.defence_chaser_keeper_strategies[team] = strategy
        self._update_defence_call()
        return True

    def set_seeker_tactic(self, team: int, tactic: str) -> bool:
        """Choose what the beaters of `team` do while the seekers are on pitch (one of BeaterSeekerFocus.TACTICS), from now on."""
        if tactic not in BeaterSeekerFocus.TACTICS:
            return False
        self.beater_seeker_focus.choices[team] = tactic
        return True

    def observe(self, cpu_player_ids: List[str]) -> None:
        """Take note of the possession without deciding anything, so that `tactics_state` and `request_move` work before the first step."""
        self._bind_cpu_players(cpu_player_ids)
        self._possession_events(self._actual_possession_team())

    def request_move(self, team: int, move_name: str) -> bool:
        """Play the move for `team` as soon as it is possible (`move_requests`), instead of an earlier request. Only while it attacks."""
        if self._previous_possession_team != team or move_name not in self._offered_moves():
            return False
        self.move_requests[team] = MoveRequest(move_name)
        return True

    def tactics_state(self, team: int) -> dict:
        """
        What the humans of `team` see of its tactics: 'choice' (their defence tactic, None: drawn), 'phase' ('attack', 'defence' or
        None before the first possession), in defence the 'tactic' played, in attack the 'moves' (name -> whether it is
        possible right now) and the 'requested' one that waits or runs. Moves the computer started are not told.
        'seeker_tactic': what the beaters do in the seeker phase, None while the seekers are not on pitch, and 'seeker_choice': the one
        chosen by the humans, None: drawn.
        """
        phase = None
        if self._previous_possession_team is not None:
            phase = 'attack' if self._previous_possession_team == team else 'defence'
        moves = {}
        requested = None
        if phase == 'attack':
            cpu_ids = {player.id for player in self.cpu_players}
            moves = {name: self.MOVE_CLASSES[name].request_problem(self, team, cpu_ids) is None for name in self._offered_moves()}
            if team in self.move_requests:
                requested = self.move_requests[team].name
            else:
                requested = next((move.name for move in self.active_moves if move.forced and move.team == team), None)
        return {
            'choice': self.defence_choices[team],
            'phase': phase,
            'tactic': self._defence_tactic(team) if phase == 'defence' else None,
            'moves': moves,
            'requested': requested,
            'seeker_tactic': self.beater_seeker_focus.tactic(team),
            'seeker_choice': self.beater_seeker_focus.choices[team],
        }

    def _offered_moves(self) -> List[str]:
        """The requestable moves that the config has."""
        names = {spec.move_class.name for spec in self.move_specs}
        return [name for name in self.REQUESTABLE_MOVES if name in names]

    def _defence_strategy(self, tactic: str) -> BaseStrategy:
        """The chaser/keeper strategy of a defence tactic."""
        return self.box_defence_chaser_keeper if tactic == 'box' else self.hoop_defence_chaser_keeper

    def _defence_tactic(self, team: int) -> Optional[str]:
        """The tactic `team` plays, or played last, None if it has not defended yet."""
        if team in self.high_guard_teams or self.defence_choices[team] == self.HIGH_GUARD:
            return self.HIGH_GUARD
        strategy = self.defence_chaser_keeper_strategies.get(team)
        if strategy is None:
            return None
        return 'box' if strategy is self.box_defence_chaser_keeper else 'hoop'

    def _update_defence_call(self) -> None:
        """Announce the tactic of the team that actually defends when it starts defending or changes its tactic."""
        if self._previous_possession_team is None:
            return
        team = 1 - self._previous_possession_team
        tactic = self._defence_tactic(team)
        call = self.defence_call
        if tactic is None or (call is not None and (call.team, call.tactic) == (team, tactic)):
            return
        self.defence_call = DefenceCall(call.number + 1 if call is not None else 1, team, tactic)

    def make_move(self, dt: float, cpu_player_ids: List[str]):
        """Run one decision cycle for all controlled players, in the order of the class docstring. `dt`: game seconds per computer player step."""
        self._bind_cpu_players(cpu_player_ids)
        self.game_time += dt
        for skill in self.skills.values():
            skill.begin_step(self.game_time)
        self.beater_throw_decider.update_pending_throws(self.logic.state)
        possession = self._profile_call('orchestrator.possession_calculator', self.possession_calculator, dt)
        possession_team = self._actual_possession_team()
        events = self._possession_events(possession_team)
        attack_team = possession.team
        # with no attacking team (all chasers/keepers knocked out) team 0 defends
        defence_team = 1 - attack_team if attack_team is not None else 0
        anticipated_position, anticipated_carrier_id = self._anticipate_volleyball(possession)
        self._record_view(anticipated_position, anticipated_carrier_id)
        ctx = StepContext(
            dt=dt,
            game_time=self.game_time,
            possession=possession,
            attack_team=attack_team,
            defence_team=defence_team,
            events=events,
            cpu_player_id_set=self.cpu_player_id_set,
            rosters=self.rosters,
            anticipated_volleyball_position=anticipated_position,
            anticipated_carrier_id=anticipated_carrier_id,
            anticipation={team: skill.anticipation for team, skill in self.skills.items()},
            defence_views={team: self._defence_view(skill.defence_delay) for team, skill in self.skills.items()},
        )
        self._select_defence_strategy(ctx)
        self._update_defence_call()
        self._profile_call('orchestrator.update_moves', self._update_moves, ctx)
        if self.move_requests:
            self._start_requested_moves(ctx)
        self._profile_call('orchestrator.sample_moves', self._sample_moves, ctx)

        steerable_ids = self._ids_without_move(ctx)
        chased_dodgeball_ids = {0: set(), 1: set()} # per team, free dodgeballs a beater runs to outside of the DodgeballAssigner
        for move in self.active_moves:
            chased_dodgeball_ids[move.team] |= move.chased_dodgeball_ids()
        if self.dodgeball_pass_fetch is not None:
            # a sure second dodgeball goes before a tactic that has not thrown yet
            yielding_moves = [move for move in self.active_moves if move.yields_to_pass_fetch()]
            startable_ids = set(steerable_ids).union(*(move.participant_ids for move in yielding_moves))
            pass_fetch_ids = self._profile_call('orchestrator.dodgeball_pass_fetch', self.dodgeball_pass_fetch,
                                                ctx, set(steerable_ids), startable_ids, chased_dodgeball_ids)
            if pass_fetch_ids:
                left_moves = [move for move in yielding_moves if not pass_fetch_ids.isdisjoint(move.participant_ids)]
                for move in left_moves:
                    move.end(MoveStatus.ABORTED, "pass_and_fetch")
                    self._finish_move(ctx, move)
                if left_moves:
                    self.active_moves = [move for move in self.active_moves if move not in left_moves]
                    steerable_ids = self._ids_without_move(ctx)
                steerable_ids = [player_id for player_id in steerable_ids if player_id not in pass_fetch_ids]
            for team, pass_fetch in self.dodgeball_pass_fetch.active.items():
                chased_dodgeball_ids[team].add(pass_fetch.fetch_ball_id)
        steerable_id_set = set(steerable_ids)

        assigned_beater_ids = self._profile_call('orchestrator.dodgeball_assigner', self.dodgeball_assigner, steerable_id_set, chased_dodgeball_ids)
        # beaters with a seeker focus play the seeker game instead of the base beater strategies
        seeker_focus_ids = {team: [player_id for player_id in self.beater_seeker_focus.select(team) if player_id in steerable_id_set] for team in (0, 1)}
        if seeker_focus_ids[0] or seeker_focus_ids[1]:
            excluded = set(seeker_focus_ids[0]) | set(seeker_focus_ids[1])
            steerable_ids = [player_id for player_id in steerable_ids if player_id not in excluded]
        self._profile_call('orchestrator.high_guard_conditions', self._update_high_guard, ctx)
        defence_ids = [player_id for player_id in steerable_ids if self.logic.state.players[player_id].team != attack_team]
        if defence_team in self.high_guard_teams:
            defence_strategies = [self.high_guard_chaser_keeper, self.high_guard_beater]
        else:
            defence_strategies = [self.defence_chaser_keeper_strategies[defence_team], self.hoop_defence_beater]
        for strategy in defence_strategies:
            self._profile_call(f'orchestrator.{type(strategy).__name__}', strategy, ctx, defence_team, defence_ids, assigned_beater_ids)
        if attack_team is not None:
            attack_ids = [player_id for player_id in steerable_ids if self.logic.state.players[player_id].team == attack_team]
            for strategy in self.attack_strategies:
                self._profile_call(f'orchestrator.{type(strategy).__name__}', strategy, ctx, attack_team, attack_ids, assigned_beater_ids)
        # TODO: with no attacking team (all chasers/keepers knocked out), only team 0 defends
        for team in (0, 1):
            if seeker_focus_ids[team]:
                self._profile_call('orchestrator.BeaterSeekerFocus', self.beater_seeker_focus, ctx, team, seeker_focus_ids[team], assigned_beater_ids)
        self._steer_contester(ctx, steerable_id_set)
        self._profile_call('orchestrator.interceptors', self._steer_interceptors, ctx, steerable_id_set)

        for move in self.active_moves:
            self._profile_call(f'orchestrator.move.{move.name}', move.step, ctx)
            if move.forced:
                self._keep_off_own_hoops(move, ctx)
        self._miss_tackles()
        self.seeker_director.update_seeker_direction(dt, self.cpu_seekers)
        self._hold_charging_input()
        self._profile_call('orchestrator.boundary_brake', self._brake_at_boundary, dt)
        self._profile_call('orchestrator.dodgeball_dodger', self.dodgeball_dodger, self.cpu_players + self.cpu_seekers)

    def _ids_without_move(self, ctx: StepContext) -> List[str]:
        """CPU players (without seekers) that no active move controls."""
        move_controlled_ids = set()
        for move in self.active_moves:
            move_controlled_ids |= move.controlled_player_ids(ctx)
        return [player.id for player in self.cpu_players if player.id not in move_controlled_ids]

    def _anticipate_volleyball(self, possession: VolleyballPossession) -> Tuple[Vector2, Optional[str]]:
        """
        Where the volleyball will be caught and by whom: for a pass or shot in flight the predicted ball position
        when the expected holder reaches it, otherwise the volleyball's position and its (expected) holder.
        """
        volleyball = self.logic.state.volleyball
        position = Vector2(volleyball.position.x, volleyball.position.y)
        carrier_id = possession.player_id
        if volleyball.holder_id is not None or volleyball.is_dead or possession.interception_times is None:
            return position, carrier_id
        catch_time = possession.interception_times.get(carrier_id)
        if catch_time is None:
            return position, carrier_id
        return self.interception_calculator.predict_entity_position(volleyball, catch_time), carrier_id

    def _record_view(self, anticipated_position: Vector2, anticipated_carrier_id: Optional[str]) -> None:
        """Append the volleyball and the chasers/keepers of this step to the view history and drop the steps before the longest `defence_delay`."""
        volleyball = self.logic.state.volleyball
        self._view_history.append((self.game_time, DefenceView(
            Vector2(volleyball.position.x, volleyball.position.y), volleyball.holder_id, anticipated_position, anticipated_carrier_id,
            motions={player.id: (player.position.x, player.position.y, player.velocity.x, player.velocity.y)
                     for player in self.logic.state.players.values() if player.role in (PlayerRole.CHASER, PlayerRole.KEEPER)})))
        oldest_needed = self.game_time - max(skill.defence_delay for skill in self.skills.values())
        while len(self._view_history) > 1 and self._view_history[1][0] <= oldest_needed:
            self._view_history.popleft()

    def _defence_view(self, delay: float) -> DefenceView:
        """
        The volleyball and chasers/keepers as they were `delay` game seconds ago (the oldest known view if the history is shorter): positions
        interpolated between the steps, holder and carrier of the step before that time.
        """
        if delay <= 0:
            return self._view_history[-1][1]
        seen_time = self.game_time - delay
        before_time, before = self._view_history[0]
        after_time, after = before_time, before
        for after_time, after in self._view_history:
            if after_time > seen_time:
                break
            before_time, before = after_time, after
        fraction = (seen_time - before_time) / (after_time - before_time) if after_time > before_time else 0.0

        def between(a: Vector2, b: Vector2) -> Vector2:
            return Vector2(a.x + fraction * (b.x - a.x), a.y + fraction * (b.y - a.y))
        return DefenceView(between(before.volleyball_position, after.volleyball_position), before.holder_id,
                           between(before.anticipated_position, after.anticipated_position), before.anticipated_carrier_id, is_late=True,
                           motions={player_id: tuple(a + fraction * (b - a) for a, b in zip(motion, after.motions[player_id]))
                                    for player_id, motion in before.motions.items()})

    def _sees_loose_volleyball(self, ctx: StepContext, team: int) -> bool:
        """Whether `team` has noticed that nobody holds the loose volleyball: at once without a late view or after its own throw."""
        view = ctx.defence_views[team]
        return not view.is_late or view.holder_id is None or self.logic.state.volleyball.possession_team == team

    def _miss_tackles(self) -> None:
        """CPU chasers/keepers let go of the tackle if their team's skill level lets them miss the volleyball holder."""
        volleyball = self.logic.state.volleyball
        if volleyball is None or volleyball.holder_id is None:
            return
        holder = self.logic.state.players[volleyball.holder_id]
        for player in self.cpu_players:
            if (player.is_holding_tackle and player.team != holder.team and player.role in (PlayerRole.CHASER, PlayerRole.KEEPER)
                    and not self.skills[player.team].tackles(player.id, holder.id)):
                player.is_holding_tackle = False

    def _steer_contester(self, ctx: StepContext, steerable_id_set: set) -> None:
        """
        The other team's fastest player races for a loose volleyball it can nearly reach first, overriding its base
        strategy (skill level: not without anticipation, and with a late defence only once it sees the volleyball loose).
        """
        possession = ctx.possession
        contester_id = possession.contester_id
        if contester_id is None or contester_id not in steerable_id_set:
            return
        contester = self.logic.state.players[contester_id]
        if contester.is_knocked_out or not self.skills[contester.team].anticipation or not self._sees_loose_volleyball(ctx, contester.team):
            return
        aim = possession.contester_intercepting_position
        contester.direction = Vector2(aim.x - contester.position.x, aim.y - contester.position.y)

    def try_score(self, volleyball, carrier, roster: TeamRoster) -> bool:
        """For the moves: shoot if the decision model says so, the ActionEvaluator ('value') or the ScoreAttempter rules. Returns whether a shot was started."""
        if self.action_evaluator.enabled:
            return self.action_evaluator.decide_shot(volleyball, carrier, roster)
        return self.score_attempter.attempt(volleyball, carrier, roster.opponent_hoops, roster.opponent_chaser_keeper_ids)

    def pass_is_good(self, volleyball, carrier, pass_option, roster: TeamRoster, beam_threshold: float) -> bool:
        """Whether a move should play this pass: it beats holding ('value'), or it is safe by the PassEvaluator rules (`beam_threshold` only counts for its 'beam' model)."""
        if self.action_evaluator.enabled:
            return self.action_evaluator.pass_beats_holding(volleyball, carrier, pass_option, roster)
        return self.pass_evaluator.is_safe(pass_option, beam_threshold)

    def _hold_charging_input(self) -> None:
        """
        Keep the stick input of CPU players charging a throw. Whether to throw is decided when the charge starts, for
        where the held ball will be at the release if the thrower keeps its input (ChargedThrow.release_origin); steering
        the thrower elsewhere during the charge moves the release point (the throw is only aimed again from there).
        Runs after the strategies and moves, before dodging (dodging a dodgeball still wins).
        """
        if not self.hold_input_while_charging:
            return
        process_action_logic = self.logic.process_action_logic
        held = {}
        for player in self.cpu_players:
            if not process_action_logic.is_charging_throw(player.id):
                continue
            direction = self._charge_directions.get(player.id)
            if direction is None:
                # the charge started in this step: its aim was computed with the input set in this step
                direction = Vector2(player.direction.x, player.direction.y)
            else:
                player.direction = Vector2(direction.x, direction.y)
            held[player.id] = direction
        self._charge_directions = held

    def _brake_at_boundary(self, dt: float) -> None:
        """
        The holder of the volleyball, or while it is loose every chaser/keeper (whoever picks it up keeps its momentum),
        slows down in time to stop in front of the boundary line. Carrying the volleyball over it is a turnover.

        Not for a dead volleyball: the game logic steers its keeper, who is stopped at the line
        (GameState.boundary_protected_until). Neither for an inbounder, also steered by the game logic.
        """
        volleyball = self.logic.state.volleyball
        if self.boundary_brake is None or volleyball is None or volleyball.is_dead:
            return
        for player in self.cpu_players:
            if player.role not in (PlayerRole.CHASER, PlayerRole.KEEPER) or player.is_knocked_out or player.inbounding is not None:
                continue
            if volleyball.holder_id is None or volleyball.holder_id == player.id:
                self.boundary_brake(player, dt)

    def _steer_interceptors(self, ctx: StepContext, steerable_id_set: set) -> None:
        """
        Defenders go for a pass or shot in flight if they can reach it in time.

        The deadline is when the throwing team's fastest chaser/keeper gets the volleyball (the receiver)
        or when the volleyball passes one of the defending team's hoops (a shot), whichever is first.
        Every steerable chaser/keeper of the defenders that reaches the volleyball at most `intercept_margin` game seconds
        after the deadline runs to its interception point, if its team anticipates (skill level) and
        after the team's reaction time. A late defence starts once it sees the volleyball loose.
        """
        possession = ctx.possession
        if self.intercept_margin is None or possession.interception_times is None:
            return
        state = self.logic.state
        volleyball = state.volleyball
        throwing_team = volleyball.possession_team
        if throwing_team is None or volleyball.holder_id is not None or volleyball.is_dead:
            return
        if not self._sees_loose_volleyball(ctx, 1 - throwing_team):
            return
        times = possession.interception_times
        # the thrower cannot catch its own throw right away (catch cooldown), so it does not set the deadline
        deadline = min((time for player_id, time in times.items()
                        if state.players[player_id].team == throwing_team and player_id != volleyball.previous_thrower_id), default=float('inf'))
        deadline = min(deadline, self._hoop_arrival_time(volleyball, 1 - throwing_team))
        if deadline == float('inf'):
            return
        for player_id, time in times.items():
            player = state.players[player_id]
            if player.team == throwing_team or player_id not in steerable_id_set or player.is_knocked_out:
                continue
            skill = self.skills[player.team]
            if not skill.anticipation:
                continue
            # goes for it once it could reach it for the team's reaction time
            if skill.reacted('intercept', player_id, time <= deadline + self.intercept_margin):
                aim = self.interception_calculator.get_aim_position(player, volleyball, time)
                player.direction = Vector2(aim.x - player.position.x, aim.y - player.position.y)

    def _hoop_arrival_time(self, volleyball, defending_team: int) -> float:
        """Game seconds until the free volleyball passes through one of `defending_team`'s hoops, inf if it does not."""
        vx, vy = volleyball.velocity.x, volleyball.velocity.y
        speed = (vx ** 2 + vy ** 2) ** 0.5
        if vx == 0:
            return float('inf')
        best = float('inf')
        for hoop in self.rosters[defending_team].own_hoops:
            fraction = (hoop.position.x - volleyball.position.x) / vx # in units of velocity
            if fraction <= 0:
                continue
            crossing_y = volleyball.position.y + vy * fraction
            if abs(crossing_y - hoop.position.y) > hoop.radius:
                continue
            distance = speed * fraction
            best = min(best, self.interception_calculator.arrival_time(volleyball, speed, distance))
        return best

    def _actual_possession_team(self) -> Optional[int]:
        """
        Team actually in volleyball possession: the holder's team, kept while the volleyball is in flight,
        or the team the volleyball is turned over or inbounded to. None for a loose volleyball (e.g. after a beat).
        Unlike the possession calculator, it does not follow the predicted interceptor of a pass.
        """
        state = self.logic.state
        volleyball = state.volleyball
        for player_id in (volleyball.turnover_to_player, volleyball.inbounder):
            if player_id is not None:
                return state.players[player_id].team
        return volleyball.possession_team

    def _possession_events(self, possession_team: Optional[int]) -> PossessionEvents:
        """Goal and turnover of the actual possession since the previous step. A goal flips possession too, so it is checked first."""
        events = PossessionEvents()
        score = self.logic.state.score
        for team in (0, 1):
            if score[team] > self._previous_score[team]:
                events.goal_scored_by = team
        if (events.goal_scored_by is None
                and possession_team is not None
                and self._previous_possession_team is not None
                and possession_team != self._previous_possession_team):
            events.turnover_from = self._previous_possession_team
        self._previous_score = list(score)
        if possession_team is not None:
            self._previous_possession_team = possession_team
            self.beater_seeker_focus.possession_team = possession_team
        return events

    def _select_defence_strategy(self, ctx: StepContext) -> None:
        """
        Choose hoop or box defence for the chasers/keeper each time a team actually starts defending
        (goal or turnover), not when the predicted interceptor of a pass flips. Also draws whether the team may play
        the high guard in this defence, which `_update_high_guard` then starts; a human choice replaces both draws.
        """
        if ctx.events.goal_scored_by is not None:
            team = ctx.events.goal_scored_by # the scoring team defends the restart
        elif ctx.events.turnover_from is not None:
            team = ctx.events.turnover_from
        elif ctx.defence_team not in self.defence_chaser_keeper_strategies:
            team = ctx.defence_team # first time this team defends
        else:
            return
        # no random draw for a tactic chosen by humans or for probability 0 or 1, so traces stay reproducible
        if self.defence_choices[team] is not None:
            use_box_defence = self.defence_choices[team] == 'box'
        elif self.box_defence_probability <= 0:
            use_box_defence = False
        elif self.box_defence_probability >= 1:
            use_box_defence = True
        else:
            use_box_defence = random.random() < self.box_defence_probability
        strategy = self.box_defence_chaser_keeper if use_box_defence else self.hoop_defence_chaser_keeper
        strategy.reset(team)
        self.defence_chaser_keeper_strategies[team] = strategy
        self.logger.info("Defence strategy: team=%s %s", team, type(strategy).__name__)
        if self.defence_choices[team] is not None or self.high_guard_probability <= 0:
            self.high_guard_allowed[team] = self.defence_choices[team] == self.HIGH_GUARD
        else:
            self.high_guard_allowed[team] = self.high_guard_probability >= 1 or random.random() < self.high_guard_probability

    def _update_high_guard(self, ctx: StepContext) -> None:
        """
        End running high guards and start one if it was drawn for this defence and its conditions hold (HighGuardConditions).
        It replaces the hoop or box defence and can start again in the same defence. One chosen by humans starts
        at once and goes on until the volleyball is won or a goal is conceded.
        """
        possession_team = self._previous_possession_team # the last actual one, so it stays during passes and after a beat
        changed = False
        for team in sorted(self.high_guard_teams):
            is_chosen = self.defence_choices[team] == self.HIGH_GUARD
            reason = self.high_guard_conditions.end_reason(
                ctx, self.rosters[team], possession_team, set(self.beater_seeker_focus.focus_ids(team)), is_chosen)
            if reason is not None:
                self.high_guard_teams.discard(team)
                if is_chosen:
                    self.high_guard_allowed[team] = False # until the next defence
                self.logger.info("High guard ended: team=%s reason=%s", team, reason)
                changed = True
        team = ctx.defence_team
        if (self.high_guard_allowed[team] and not changed and team not in self.high_guard_teams and possession_team == 1 - team
                and (self.defence_choices[team] == self.HIGH_GUARD
                     or self.high_guard_conditions.can_start(self.rosters[team], set(self.beater_seeker_focus.focus_ids(team))))):
            self.high_guard_chaser_keeper.reset(team)
            self.high_guard_teams.add(team)
            self.logger.info("High guard started: team=%s", team)
            changed = True
        if changed:
            self._update_defence_call()

    def _update_moves(self, ctx: StepContext) -> None:
        """Remove moves whose stop criteria are met and start their cooldown."""
        still_running = []
        for move in self.active_moves:
            if move.update_status(ctx) == MoveStatus.RUNNING:
                still_running.append(move)
            else:
                self._finish_move(ctx, move)
        self.active_moves = still_running

    def _finish_move(self, ctx: StepContext, move: Move) -> None:
        """Start the cooldown of an ended move and log its end. The caller removes it from `active_moves`."""
        spec = next(spec for spec in self.move_specs if spec.move_class is type(move))
        self._move_cooldown_until[(move.name, move.team)] = ctx.game_time + spec.cooldown
        self.logger.info(
            "Move ended: %s team=%s status=%s reason=%s duration=%.1f %s",
            move.name, move.team, move.status.value, move.end_reason, ctx.game_time - move.start_time, move.describe(),
        )

    def _start_requested_moves(self, ctx: StepContext) -> None:
        """
        Start the moves humans asked for, instead of the moves and the pass and fetch of the computer they would share a
        group or a player with. A request waits while it is not possible or a participant is throwing, at most `move_request_timeout`.
        """
        cpu_ids = {player.id for player in self.cpu_players}
        for team, request in list(self.move_requests.items()):
            if request.deadline is None:
                request.deadline = ctx.game_time + self.move_request_timeout
            if self._previous_possession_team != team or ctx.game_time > request.deadline:
                del self.move_requests[team]
                continue
            spec = next(spec for spec in self.move_specs if spec.move_class.name == request.name)
            move = spec.move_class.try_start(self, ctx, team, cpu_ids, logger=self.logger, forced=True, **spec.params)
            if move is None or any(self.logic.process_action_logic.is_charging_throw(player_id) for player_id in move.participant_ids):
                continue
            del self.move_requests[team]
            replaced = [other for other in self.active_moves if other.team == team and (
                other.exclusive_group == move.exclusive_group or not set(other.participant_ids).isdisjoint(move.participant_ids))]
            for other in replaced:
                other.end(MoveStatus.ABORTED, "requested_move")
                self._finish_move(ctx, other)
            self.active_moves = [other for other in self.active_moves if other not in replaced]
            if self.dodgeball_pass_fetch is not None:
                pass_fetch = self.dodgeball_pass_fetch.active.get(team)
                if pass_fetch is not None and not {pass_fetch.passer_id, pass_fetch.receiver_id}.isdisjoint(move.participant_ids):
                    del self.dodgeball_pass_fetch.active[team]
            self.active_moves.append(move)
            self.logger.info("Requested move started: %s team=%s participants=%s %s",
                             move.name, team, [player_id[-4:] for player_id in move.participant_ids], move.describe())

    def _keep_off_own_hoops(self, move: Move, ctx: StepContext) -> None:
        """Requested moves can start anywhere, so their chasers/keepers need the detour around the own hoops that the base strategies take."""
        for player_id in move.controlled_player_ids(ctx):
            player = self.logic.state.players[player_id]
            if player.role in (PlayerRole.CHASER, PlayerRole.KEEPER) and not self.logic.process_action_logic.is_charging_throw(player_id):
                player.direction = self.move_around_hoop_blockages[move.team].avoid(player, player.direction, lookahead_distance=player.max_speed * ctx.dt)

    def _sample_moves(self, ctx: StepContext) -> None:
        """Roll each registered move for the attack and defence team, and start it if its start condition holds."""
        for team, side in ((ctx.attack_team, 'attack'), (ctx.defence_team, 'defence')):
            if team is None:
                continue
            for spec in self.move_specs:
                move_class = spec.move_class
                if move_class.side != side or spec.start_probability_per_second <= 0:
                    continue
                if any(type(move) is move_class and move.team == team for move in self.active_moves):
                    continue
                if move_class.exclusive_group is not None and any(
                        move.exclusive_group == move_class.exclusive_group and move.team == team for move in self.active_moves):
                    continue
                if ctx.game_time < self._move_cooldown_until.get((move_class.name, team), float('-inf')):
                    continue
                # probability per step for a probability per game second, independent of dt
                step_probability = 1 - (1 - spec.start_probability_per_second) ** ctx.dt
                if random.random() >= step_probability:
                    continue
                taken_ids = set()
                for move in self.active_moves:
                    taken_ids |= set(move.participant_ids)
                if self.dodgeball_pass_fetch is not None:
                    taken_ids |= self.dodgeball_pass_fetch.participant_ids()
                available_cpu_ids = {player.id for player in self.cpu_players if player.id not in taken_ids}
                move = move_class.try_start(self, ctx, team, available_cpu_ids, logger=self.logger, **spec.params)
                if move is not None:
                    self.active_moves.append(move)
                    self.logger.info(
                        "Move started: %s team=%s participants=%s carrier=%s %s",
                        move.name, team, [player_id[-4:] for player_id in move.participant_ids],
                        (self.logic.state.volleyball.holder_id or '')[-4:], move.describe(),
                    )
