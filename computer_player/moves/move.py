"""Base class of the computer players' moves: temporary team plays sampled and run by the ComputerPlayerOrchestrator."""
from abc import ABC, abstractmethod
from enum import Enum
import logging
from typing import TYPE_CHECKING, List, Optional, Set

from computer_player.base_strategy import StepContext

if TYPE_CHECKING:
    from computer_player.computer_player_orchestrator import ComputerPlayerOrchestrator


class MoveStatus(Enum):
    """State of a move. Anything but RUNNING ends it and starts its cooldown."""
    RUNNING = "running"
    SUCCESS = "success"
    FAILURE = "failure"
    ABORTED = "aborted" # ended for reasons outside the move, e.g. human takeover or a restart


class Move(ABC):
    """
    A team play that makes a subset of a team's players behave differently from the base strategy.

    The orchestrator samples moves with a probability per game second. A move starts when its
    start condition holds (`try_start`), steers its `controlled_player_ids` instead of the
    base strategies, and ends when `update_status` returns anything but RUNNING.

    Moves can also be requested by a human teammate (ComputerPlayerOrchestrator.request_move). Such a
    `forced` move starts whenever it is possible at all (`request_problem` is None), however bad the
    situation is for it.
    """
    name: str = "move"
    side: str = "attack" # 'attack' or 'defence'
    exclusive_group: Optional[str] = None # moves of the same group never run at the same time for one team
    forced: bool = False # requested by a human: conditions of the situation are waived at the start and later

    def __init__(self,
                 orchestrator: 'ComputerPlayerOrchestrator',
                 team: int,
                 participant_ids: List[str],
                 start_time: float,
                 max_duration: float,
                 logger: Optional[logging.Logger] = None):
        """Store the team, the participating players and the timeout."""
        self.orchestrator = orchestrator
        self.logic = orchestrator.logic
        self.team = team
        self.participant_ids = participant_ids
        self.start_time = start_time
        self.max_duration = max_duration # game seconds
        self.logger = logger or logging.getLogger("computer_player")
        self.status = MoveStatus.RUNNING
        self.end_reason: Optional[str] = None

    def end(self, status: MoveStatus, reason: str) -> None:
        """Stop the move; the orchestrator removes it at the next status check."""
        if self.status == MoveStatus.RUNNING:
            self.status = status
            self.end_reason = reason

    def update_status(self, ctx: StepContext) -> MoveStatus:
        """Check the timeout and the move's own stop criteria. Called at the start of every step."""
        if self.status == MoveStatus.RUNNING:
            if ctx.game_time - self.start_time > self.max_duration:
                self.end(MoveStatus.FAILURE, "timeout")
            else:
                self._update_status(ctx)
        return self.status

    @classmethod
    @abstractmethod
    def try_start(cls,
                  orchestrator: 'ComputerPlayerOrchestrator',
                  ctx: StepContext,
                  team: int,
                  available_cpu_ids: Set[str],
                  **params) -> Optional['Move']:
        """
        Return a new move if its start condition holds for `team`, otherwise None.
        Requestable moves also take `forced`: start although only `request_problem` is None.

        `available_cpu_ids` are the CPU steered players (without seekers) that take part in no active move.
        `params` is the move's entry in Config.COMPUTER_PLAYER_KWARGS['moves'] without the start probability and cooldown.
        """
        pass

    @classmethod
    def request_problem(cls, orchestrator: 'ComputerPlayerOrchestrator', team: int, cpu_ids: Set[str]) -> Optional[str]:
        """Why a human of `team` cannot have this move right now, None if it can start. `cpu_ids`: CPU steered players without seekers."""
        return "not_requestable"

    @staticmethod
    def volleyball_problem(orchestrator: 'ComputerPlayerOrchestrator', team: int, cpu_ids: Set[str], cpu_carrier: bool) -> Optional[str]:
        """`request_problem` of the volleyball moves: a chaser/keeper of `team` (a CPU one if `cpu_carrier`) has to hold the live volleyball."""
        state = orchestrator.logic.state
        volleyball = state.volleyball
        if (volleyball is None or volleyball.holder_id is None or volleyball.is_dead
                or volleyball.inbounder is not None or volleyball.turnover_to_player is not None):
            return "volleyball_not_held"
        if volleyball.holder_id not in orchestrator.rosters[team].chaser_keeper_ids or state.players[volleyball.holder_id].is_knocked_out:
            return "volleyball_not_held"
        if cpu_carrier and volleyball.holder_id not in cpu_ids:
            return "human_carrier"
        return None

    @staticmethod
    def free_teammates(orchestrator: 'ComputerPlayerOrchestrator', team: int, cpu_ids: Set[str]) -> List[str]:
        """CPU chasers/keepers of `team` on stick that do not hold the volleyball."""
        state = orchestrator.logic.state
        return [player_id for player_id in orchestrator.rosters[team].chaser_keeper_ids
                if player_id in cpu_ids and player_id != state.volleyball.holder_id and not state.players[player_id].is_knocked_out]

    @staticmethod
    def opponents_on_stick(orchestrator: 'ComputerPlayerOrchestrator', team: int) -> List[str]:
        """Opponent chasers/keepers of `team` that are not knocked out."""
        players = orchestrator.logic.state.players
        return [player_id for player_id in orchestrator.rosters[team].opponent_chaser_keeper_ids if not players[player_id].is_knocked_out]

    @abstractmethod
    def _update_status(self, ctx: StepContext) -> None:
        """Call `end` when a success or failure criterion is met."""
        pass

    @abstractmethod
    def controlled_player_ids(self, ctx: StepContext) -> Set[str]:
        """Players the base strategies must not steer in this step."""
        pass

    def chased_dodgeball_ids(self) -> Set[str]:
        """Free dodgeballs a participant is running to. No other beater of the team is sent after them."""
        return set()

    def yields_to_pass_fetch(self) -> bool:
        """Whether a participant may leave the move (which then ends) for a DodgeballPassFetch."""
        return False

    @abstractmethod
    def step(self, ctx: StepContext) -> None:
        """Steer, pass and score for the controlled players. Runs after the base strategies."""
        pass

    def describe(self) -> str:
        """Short summary for the move-started and move-ended log lines."""
        return ""
