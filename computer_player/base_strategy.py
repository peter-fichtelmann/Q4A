"""
Data shared by all parts of the computer player during one step (TeamRoster, StepContext) and the
base class of the strategies the ComputerPlayerOrchestrator runs.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
import logging
from typing import Dict, List, Optional, Set, Tuple

from core.entities import Hoop, PlayerRole, Vector2
from core.game_logic.game_logic import GameLogic
from computer_player.volleyball_possession_calculator import VolleyballPossession


@dataclass
class TeamRoster:
    """Static per-team lookups. Players and hoops are fixed once the game has started."""
    team: int
    own_hoops: List[Hoop]
    opponent_hoops: List[Hoop]
    chaser_keeper_ids: List[str]
    beater_ids: List[str]
    opponent_chaser_keeper_ids: List[str]
    opponent_beater_ids: List[str]
    seeker_ids: List[str] = field(default_factory=list)
    opponent_seeker_ids: List[str] = field(default_factory=list)

    @classmethod
    def build(cls, state, team: int) -> 'TeamRoster':
        """Collect hoops and player ids of `team` and its opponent in game-state order."""
        roster = cls(team, [], [], [], [], [], [])
        for hoop in state.hoops.values():
            if hoop.team == team:
                roster.own_hoops.append(hoop)
            else:
                roster.opponent_hoops.append(hoop)
        for player in state.players.values():
            own = player.team == team
            if player.role in (PlayerRole.CHASER, PlayerRole.KEEPER):
                (roster.chaser_keeper_ids if own else roster.opponent_chaser_keeper_ids).append(player.id)
            elif player.role == PlayerRole.BEATER:
                (roster.beater_ids if own else roster.opponent_beater_ids).append(player.id)
            elif player.role == PlayerRole.SEEKER:
                (roster.seeker_ids if own else roster.opponent_seeker_ids).append(player.id)
        return roster


@dataclass
class PossessionEvents:
    """What changed in volleyball possession since the previous computer player step."""
    goal_scored_by: Optional[int] = None # team whose score went up
    turnover_from: Optional[int] = None # team that lost possession without scoring


@dataclass
class DefenceView:
    """The volleyball and the chasers/keepers as a defending team sees them: now, or `TeamSkill.defence_delay` game seconds ago (`is_late`)."""
    volleyball_position: Vector2
    holder_id: Optional[str] # None: the volleyball is not held
    anticipated_position: Vector2 # like StepContext.anticipated_volleyball_position
    anticipated_carrier_id: Optional[str]
    is_late: bool = False
    motions: Dict[str, Tuple[float, float, float, float]] = field(default_factory=dict) # chaser/keeper id -> x, y (m), velocity x, y (m per game second)


@dataclass
class StepContext:
    """Everything strategies and moves share during one computer player step."""
    dt: float # game seconds since the previous computer player step
    game_time: float # accumulated dt of the computer player steps, not GameState.game_time
    possession: VolleyballPossession # predicted for a loose volleyball
    attack_team: Optional[int] # team of `possession`, None if all chasers/keepers are knocked out and none can reach the loose volleyball
    defence_team: Optional[int] # the other team (team 0 without an attacking team)
    events: PossessionEvents # from the actual possession, not the predicted one
    cpu_player_id_set: Set[str] # all CPU steered players, seekers and players steered by a move included
    rosters: Dict[int, TeamRoster] = field(default_factory=dict)
    # where the volleyball will be caught during a pass in flight (its position otherwise), and by whom
    anticipated_volleyball_position: Optional[Vector2] = None
    anticipated_carrier_id: Optional[str] = None
    # team -> whether it plays against the anticipated volleyball (skill level); a missing team does
    anticipation: Dict[int, bool] = field(default_factory=dict)
    defence_views: Dict[int, DefenceView] = field(default_factory=dict) # team -> the volleyball as its defence sees it

    def anticipates(self, team: int) -> bool:
        """Whether `team` plays against where a pass in flight will be caught, instead of where the volleyball is."""
        return self.anticipation.get(team, True)

    def anticipated_position_for(self, team: int) -> Optional[Vector2]:
        """The anticipated volleyball position if `team` anticipates, else None."""
        return self.anticipated_volleyball_position if self.anticipates(team) else None


class BaseStrategy(ABC):
    """
    Default behaviour of one role group (chasers+keeper or beaters) of one side (attack or defence),
    or of the beaters with a seeker focus (BeaterSeekerFocus, either side).

    Instances are built once by the orchestrator, shared by both teams, and called every step with the
    players they may steer. Players that are steered by a move or by the DodgeballPassFetch are left out.
    """
    def __init__(self, logic: GameLogic, logger: Optional[logging.Logger] = None):
        """Bind game logic."""
        self.logic = logic
        self.logger = logger or logging.getLogger("computer_player")

    def reset(self, team: int) -> None:
        """
        Clear per-team state. Called when the orchestrator selects this strategy for `team`, which it only
        does for the chaser/keeper defence (hoop or box defence, or high guard).
        """
        pass

    @abstractmethod
    def __call__(self,
                 ctx: StepContext,
                 team: int,
                 controlled_ids: List[str],
                 assigned_beater_ids: List[str]) -> None:
        """
        Steer the players of the strategy's role group among `controlled_ids` of `team` for one step.
        Beaters in `assigned_beater_ids` (of both teams) are already steered to a dodgeball by the DodgeballAssigner.
        """
        pass
