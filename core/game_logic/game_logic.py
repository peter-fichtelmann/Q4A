"""GameLogic, which updates a GameState by one tick in a fixed order of steps, and its optional step profiler."""
import logging
from dataclasses import dataclass
from functools import wraps
from time import perf_counter_ns
from typing import Optional
from core.game_state import GameState
from core.game_logic.basic_logic import BasicLogic
from core.game_logic.volleyball_logic import VolleyballLogic
from core.game_logic.dodgeball_logic import DodgeballLogic
from core.game_logic.physical_contact_logic import PhysicalContactLogic
from core.game_logic.boundary_logic import BoundaryLogic
from core.game_logic.penalty_logic import PenaltyLogic
from core.game_logic.process_action_logic import ProcessActionLogic
from core.game_logic.utility_logic import UtilityLogic
from core.game_logic.flag_runner_logic import FlagRunnerLogic

# Base logger for game logic subsystem
BASE_LOGGER = logging.getLogger('quadball.game_logic')

class GameLogic:
    """
    Implements the core game rules for quadball.
    This system is SERVER-AUTHORITATIVE, meaning the server runs this logic
    and clients trust its decisions.

    Attributes:
        state: Shared GameState instance used by all logic subsystems.
        penalty_logic: Rule enforcement for turnovers, delay of game and resets, and the referee announcements.
        basic_logic: Movement and ball physics updates.
        dodgeball_logic: Dodgeball interactions and third-dodgeball rules.
        volleyball_logic: Volleyball pickups, goals, stalled volleyball, and live/dead state.
        physical_contact_logic: Player collision resolution.
        boundary_logic: Boundary, hoop blockage, and inbounding rules.
        process_action_logic: Handles player action inputs (throw, tackle).
        utility_logic: Distance precomputation for efficient collision checks.
        flag_runner_logic: Flag runner movement, flag catch and the pause after it (Flag Seeker phase).
    """
    
    def __init__(
        self,
        game_state: GameState,
        log_level: int = logging.DEBUG,
        logger_name: Optional[str] = None,
    ):
        """
        Initialize the game logic system with a reference to the game state.

        Sets up distance tracking structures used for efficient collision detection
        and interaction checks between entities (players and balls).

        Attributes initialized:
            state: GameState reference for all rule systems.
            penalty_logic: PenaltyLogic instance created first for dependencies.
            basic_logic: BasicLogic instance for movement and collisions.
            dodgeball_logic: DodgeballLogic instance for dodgeball rules.
            volleyball_logic: VolleyballLogic instance for volleyball rules.
            physical_contact_logic: PhysicalContactLogic instance for player collisions.
            boundary_logic: BoundaryLogic instance for boundary enforcement.
            process_action_logic: ProcessActionLogic instance for player actions.
            utility_logic: UtilityLogic instance for distance precomputation.
            flag_runner_logic: FlagRunnerLogic instance for flag runner movement and flag catches.

        Args:
            game_state: The GameState instance that this system will manage.
            log_level: Logging level (e.g., logging.DEBUG, logging.INFO, logging.WARNING, logging.ERROR)
            logger_name: Optional logger name. If omitted, an instance-specific
                logger name is generated.
        """
        self.state = game_state
        if logger_name is None:
            logger_name = f"quadball.game_logic.instance.{id(self):x}"
        self.logger = logging.getLogger(logger_name)
        self.set_log_level(log_level)
        
        # Initialize distance dictionaries for all entities
        for player in self.state.players.values():
            self.state.squared_distances_player_player_dicts[player.id] = {}
        for ball in self.state.balls.values():
            self.state.squared_distances_ball_ball_dicts[ball.id] = {}
            self.state.squared_distances_ball_player_dicts[ball.id] = {}
        # entities_list = list(list(self.state.players.values()) + list(self.state.balls.values()))
        # for entity in entities_list:
        #     self.state.squared_distances_dicts[entity.id] = {}

        # Create penalty_logic first since other classes depend on it
        self.penalty_logic = PenaltyLogic(self.state, logger=self.logger)
        
        # Inject dependencies only where needed
        self.basic_logic = BasicLogic(self.state, penalty_logic=self.penalty_logic, logger=self.logger)
        self.dodgeball_logic = DodgeballLogic(self.state, penalty_logic=self.penalty_logic, logger=self.logger)
        
        self.volleyball_logic = VolleyballLogic(self.state, penalty_logic=self.penalty_logic, logger=self.logger)
        self.boundary_logic = BoundaryLogic(self.state, penalty_logic=self.penalty_logic, logger=self.logger)

        # Other classes have no cross-dependencies
        self.physical_contact_logic = PhysicalContactLogic(self.state, logger=self.logger)
        self.process_action_logic = ProcessActionLogic(self.state, logger=self.logger)
        self.utility_logic = UtilityLogic(self.state)
        self.flag_runner_logic = FlagRunnerLogic(self.state, logger=self.logger)
        self.stats = None # MatchStats, see set_stats
        self._step_profiler = _GameLogicStepProfiler()
        # # compile static functions for initial warmup of numba
        # UtilityLogic._distance_numba(0.5, 0.5, 0.5, 0.5)
        # UtilityLogic._squared_distance_numba(0.5, 0.5, 0.5, 0.5)
        # UtilityLogic._magnitude_numba(0.5, 0.5)
        # UtilityLogic._square_sum(0.5, 0.5)

    def update(self, dt: float) -> None:
        """
        Update game logic each frame (SERVER-AUTHORITATIVE).
        
        This method executes the complete game state update in a carefully ordered sequence.
        While the game is not live, only the pause after a flag catch is advanced.

        Args:
            dt: Delta game time in seconds since last frame (game seconds, not real seconds)
        """
        if self.state.is_game_live:
            # Update game time
            self.state.update_game_time(dt)
            self.flag_runner_logic.update_flag_runner_direction(dt)
            self.flag_runner_logic.update_flag_runner_velocity(dt)
            self.basic_logic.update_player_velocities(dt)

            self.flag_runner_logic._check_seeker_flag_runner_interaction(dt)

            # Check player collisions and enforce tackle effects before updating positions and after updating player velocities
            self.physical_contact_logic._check_player_collisions()
            # held tackles (CPU and human) with the contacts of this frame, before stalled volleyball and _enforce_tackle read them
            self.process_action_logic.process_holding_tackles()
            # stalled volleyball reads the tackles of this frame, so before _enforce_tackle clears them
            self.volleyball_logic._check_stalled_volleyball(dt)
            # after collisions before updating positions so setting velocity to 0 when tackling takes effect before position updates and after velocity updates
            self.physical_contact_logic._enforce_tackle()

            self.basic_logic.update_ball_velocities(dt)
            
            # Update player, ball and flag runner positions
            self.flag_runner_logic.update_flag_runner_position(dt)
            self.basic_logic.update_positions(dt)
            self.basic_logic.check_keeper_special_powers() # dodgeball immunity
            # free way for volleyball inbounder
            self.boundary_logic._inbounding_free_way(dt)
            self.boundary_logic._making_alive_keeper_free_way(dt)
            self.boundary_logic._claiming_beater_free_way(dt)
            self.boundary_logic._enforce_hoop_blockage() # after update positions because it moves chasers out of the hoop area
            self.volleyball_logic.make_volleyball_alive()
            
            self.utility_logic._calculate_distances()
            self.basic_logic._check_ball_collisions() # after distance calculation

            self.volleyball_logic._check_volleyball_possessions()
            self.dodgeball_logic._check_dodgeball_interactions()

            self.volleyball_logic._check_goals()

            self.dodgeball_logic._check_third_dodgeball(dt)
            self.penalty_logic._check_delay_of_game(dt)
            self.penalty_logic._check_resets()
            
            # Check pitch boundaries
            self.boundary_logic._enforce_pitch_boundaries() # at least after free ways and position updates
            # charged throws fill by one tick and leave once full (or at the strength a computer player chose),
            # after possessions so a ball lost this tick ends its charge
            self.process_action_logic.process_throw_charges()
            if self.stats is not None:
                self.stats.end_tick(dt)
        else:
            self.flag_runner_logic.continue_after_flag_catch(dt)

    def set_stats(self, stats) -> None:
        """Count the statistics of this game in `stats` (MatchStats) from now on; None for none. Copies do not count."""
        self.stats = stats
        for logic in (self.volleyball_logic, self.dodgeball_logic, self.process_action_logic, self.flag_runner_logic):
            logic.stats = stats

    def copy(self, log_level = None) -> 'GameLogic':
        """Return a new GameLogic instance with a copied GameState.

        Args:
            log_level: Log level of the copied instance. If None, the level of this instance.

        Returns:
            A new GameLogic object operating on a copied state (see GameState.copy for what is shared).
        """
        if log_level is None:
            log_level = self.logger.level
        return GameLogic(self.state.copy(), log_level=log_level)
    
    def set_log_level(self, log_level: int):
        """Set logger level and ensure a non-propagating stream handler exists.

        Args:
            log_level: Standard logging level value.
        """
        # Configure logger level
        self.logger.setLevel(log_level)
        if not self.logger.handlers:
            handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter('[%(levelname)s] %(name)s: %(message)s'))
            self.logger.addHandler(handler)
        self.logger.propagate = False

    def set_logger_level(self, log_level: int):
        """Backward-compatible alias for set_log_level().

        Args:
            log_level: Standard logging level value.
        """
        # Backward-compatible alias
        self.set_log_level(log_level)

    def _build_step_profile_targets(self) -> list[tuple[str, object, str]]:
        """
        Return the update() steps to profile as (label, object, method name).

        ProcessActionLogic.process_throw_charges is not included, so its time is missing in the report.
        """
        return [
            ('state.update_game_time', self.state, 'update_game_time'),
            ('flag_runner.update_flag_runner_direction', self.flag_runner_logic, 'update_flag_runner_direction'),
            ('flag_runner.update_flag_runner_velocity', self.flag_runner_logic, 'update_flag_runner_velocity'),
            ('basic.update_player_velocities', self.basic_logic, 'update_player_velocities'),
            ('physical._check_player_collisions', self.physical_contact_logic, '_check_player_collisions'),
            ('flag_runner._check_seeker_flag_runner_interaction', self.flag_runner_logic, '_check_seeker_flag_runner_interaction'),
            ('process_action.process_holding_tackles', self.process_action_logic, 'process_holding_tackles'),
            ('volleyball._check_stalled_volleyball', self.volleyball_logic, '_check_stalled_volleyball'),
            ('physical._enforce_tackle', self.physical_contact_logic, '_enforce_tackle'),
            ('basic.update_ball_velocities', self.basic_logic, 'update_ball_velocities'),
            ('flag_runner.update_flag_runner_position', self.flag_runner_logic, 'update_flag_runner_position'),
            ('basic.update_positions', self.basic_logic, 'update_positions'),
            ('basic.check_keeper_special_powers', self.basic_logic, 'check_keeper_special_powers'),
            ('boundary._inbounding_free_way', self.boundary_logic, '_inbounding_free_way'),
            ('boundary._making_alive_keeper_free_way', self.boundary_logic, '_making_alive_keeper_free_way'),
            ('boundary._claiming_beater_free_way', self.boundary_logic, '_claiming_beater_free_way'),
            ('boundary._enforce_hoop_blockage', self.boundary_logic, '_enforce_hoop_blockage'),
            ('volleyball.make_volleyball_alive', self.volleyball_logic, 'make_volleyball_alive'),
            ('utility._calculate_distances', self.utility_logic, '_calculate_distances'),
            ('basic._check_ball_collisions', self.basic_logic, '_check_ball_collisions'),
            ('volleyball._check_volleyball_possessions', self.volleyball_logic, '_check_volleyball_possessions'),
            ('dodgeball._check_dodgeball_interactions', self.dodgeball_logic, '_check_dodgeball_interactions'),
            ('volleyball._check_goals', self.volleyball_logic, '_check_goals'),
            ('dodgeball._check_third_dodgeball', self.dodgeball_logic, '_check_third_dodgeball'),
            ('penalty._check_delay_of_game', self.penalty_logic, '_check_delay_of_game'),
            ('penalty._check_resets', self.penalty_logic, '_check_resets'),
            ('boundary._enforce_pitch_boundaries', self.boundary_logic, '_enforce_pitch_boundaries'),
        ]

    def enable_step_profiling(self, reset_stats: bool = True) -> None:
        """Wrap update sub-steps with timing probes.

        Args:
            reset_stats: Whether to clear existing profile counters first.
        """
        if reset_stats:
            self._step_profiler.reset()
        self._step_profiler.attach(self._build_step_profile_targets())

    def disable_step_profiling(self) -> None:
        """Remove profiling wrappers from all instrumented update steps."""
        self._step_profiler.detach()

    def get_step_profile_report(self) -> list[dict[str, float | int | str]]:
        """Return profiling rows sorted by descending total runtime."""
        return self._step_profiler.report()

    def reset_step_profile(self) -> None:
        """Clear accumulated step-profile statistics."""
        self._step_profiler.reset()
    



@dataclass
class _StepProfileStats:
    """Call count, total and maximum runtime (ns) of one profiled step."""
    calls: int = 0
    total_ns: int = 0
    max_ns: int = 0

    def add(self, elapsed_ns: int) -> None:
        """Record one call that took elapsed_ns."""
        self.calls += 1
        self.total_ns += elapsed_ns
        if elapsed_ns > self.max_ns:
            self.max_ns = elapsed_ns


class _GameLogicStepProfiler:
    """Optional runtime profiler for selected GameLogic sub-steps."""

    def __init__(self):
        """Initialize profiler state and original-method storage."""
        self.enabled: bool = False
        self.stats: dict[str, _StepProfileStats] = {}
        self._originals: dict[tuple[int, str], tuple[object, object]] = {}

    def reset(self) -> None:
        """Clear all recorded timing statistics."""
        self.stats.clear()

    def attach(self, targets: list[tuple[str, object, str]]) -> None:
        """Attach timing wrappers to target methods.

        Args:
            targets: Tuples of (label, object, method_name) to instrument.
        """
        if self.enabled:
            return

        for label, target_obj, method_name in targets:
            key = (id(target_obj), method_name)
            if key in self._originals:
                continue

            original_method = getattr(target_obj, method_name)
            self._originals[key] = (target_obj, original_method)
            stats = self.stats.setdefault(label, _StepProfileStats())

            @wraps(original_method)
            def wrapped(*args, _original=original_method, _stats=stats, **kwargs):
                start_ns = perf_counter_ns()
                try:
                    return _original(*args, **kwargs)
                finally:
                    _stats.add(perf_counter_ns() - start_ns)

            setattr(target_obj, method_name, wrapped)

        self.enabled = True

    def detach(self) -> None:
        """Restore original methods and disable profiling."""
        if not self.enabled and not self._originals:
            return

        for (_, method_name), (target_obj, original_method) in list(self._originals.items()):
            setattr(target_obj, method_name, original_method)
        self._originals.clear()
        self.enabled = False

    def report(self) -> list[dict[str, float | int | str]]:
        """Build aggregate profiling rows (times in ms) for each instrumented step, largest total time first."""
        rows = []
        for step_name, stats in self.stats.items():
            avg_ms = (stats.total_ns / stats.calls / 1e6) if stats.calls else 0.0
            rows.append({
                'step': step_name,
                'calls': stats.calls,
                'avg_ms': avg_ms,
                'max_ms': stats.max_ns / 1e6,
                'total_ms': stats.total_ns / 1e6,
            })
        rows.sort(key=lambda item: float(item['total_ms']), reverse=True)
        return rows
