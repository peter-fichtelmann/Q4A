"""
Scenes of the tutorial section about tactics and moves, a part of TutorialDirector.

The players of these scenes are steered by the normal computer player (mode `tactics` of the ScriptedComputerPlayer),
so the trainee sees and asks for the same tactics and moves as in a game.
"""
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from computer_player.moves.move import MoveStatus
from config import Config
from core.entities import Player, PlayerRole

CHASER, KEEPER, BEATER = PlayerRole.CHASER, PlayerRole.KEEPER, PlayerRole.BEATER

# Real seconds the high guard is shown after the trainee's choice when the beaters do not hit the volleyball carrier earlier.
HIGH_GUARD_SECONDS_REAL = 12.0


@dataclass(frozen=True)
class Spot:
    """Where a player of a scene starts, seen by a team that plays towards larger x (mirrored for the other team)."""
    role: PlayerRole
    x: float # m
    y: float # m
    ball: Optional[str] = None # 'volleyball' or 'dodgeball'
    is_steered: bool = True # by the normal computer player; the others stand still


@dataclass(frozen=True)
class MoveScene:
    """The trainee asks for `move`; both teams wait until then."""
    move: str
    trainee: Spot # is_steered does not count
    own: Tuple[Spot, ...]
    opponents: Tuple[Spot, ...]


@dataclass(frozen=True)
class DefenceScene:
    """The trainee's team defends against opponents who carry the volleyball to and fro in front of its keeper zone."""
    tactic: str # played at the start
    asks_for: Optional[str] = None # completed when the trainee has chosen this tactic; None: nothing to do


@dataclass(frozen=True)
class SeekerScene:
    """The seekers chase the flag runner while one team attacks with the volleyball."""
    tactic: str # of the beaters at the start
    asks_for: Optional[str] = None # as in DefenceScene
    is_own_attack: bool = False # the trainee's team has the volleyball, otherwise the opponents


# Opponents in most scenes of the volleyball moves: chasers in front of the outer hoops
_HOOP_GUARDS = (Spot(CHASER, 45.0, 13.75), Spot(CHASER, 45.0, 19.25))

# The spots were searched for with simulations, so that the moves work out in most cases, also when somebody is a bit off.
MOVE_SCENES: Dict[str, MoveScene] = {
    'move_shift': MoveScene(
        move='volleyball_shift_drive',
        trainee=Spot(BEATER, 32, 16.5),
        own=(Spot(CHASER, 36.5, 9, ball='volleyball'), Spot(CHASER, 39, 15.5), Spot(CHASER, 37, 24), Spot(KEEPER, 33, 20.5)),
        opponents=(*_HOOP_GUARDS, Spot(CHASER, 45, 16.5), Spot(KEEPER, 40.5, 9)),
    ),
    'move_crossing': MoveScene(
        move='volleyball_crossing_drive',
        trainee=Spot(BEATER, 31, 24),
        own=(Spot(CHASER, 31.5, 10, ball='volleyball'), Spot(CHASER, 35.5, 23.5), Spot(CHASER, 28.5, 24.5), Spot(KEEPER, 25, 19)),
        opponents=(*_HOOP_GUARDS, Spot(CHASER, 43, 14), Spot(KEEPER, 44, 17.5)),
    ),
    'move_block': MoveScene(
        move='volleyball_block_drive',
        trainee=Spot(BEATER, 31, 21),
        own=(Spot(CHASER, 25, 20.5, ball='volleyball'), Spot(CHASER, 33.5, 21), Spot(CHASER, 27.5, 31), Spot(KEEPER, 32, 22)),
        opponents=(*_HOOP_GUARDS, Spot(CHASER, 43, 20.5), Spot(KEEPER, 44, 22.5)),
    ),
    'move_drive': MoveScene(
        move='volleyball_drive',
        trainee=Spot(BEATER, 32, 16.5),
        own=(Spot(CHASER, 38, 12.5, ball='volleyball'), Spot(CHASER, 37, 23), Spot(CHASER, 34.5, 17.5), Spot(KEEPER, 28, 13)),
        opponents=(Spot(CHASER, 45, 19.25), Spot(CHASER, 45, 16.5), Spot(CHASER, 39, 18), Spot(KEEPER, 43, 19.5)),
    ),
    'move_get_control': MoveScene(
        move='beater_get_control',
        trainee=Spot(CHASER, 32, 21),
        own=(Spot(CHASER, 30.5, 24, ball='volleyball', is_steered=False), Spot(BEATER, 31.5, 13.5, ball='dodgeball'), Spot(BEATER, 33.5, 17.5)),
        opponents=(Spot(BEATER, 39, 15, ball='dodgeball'), Spot(BEATER, 46.5, 24, ball='dodgeball')),
    ),
    'move_cherry_pick': MoveScene(
        move='beater_cherry_pick_claim',
        trainee=Spot(CHASER, 31, 20),
        own=(Spot(CHASER, 38.5, 16.5, ball='volleyball', is_steered=False), Spot(BEATER, 31.5, 14.5, ball='dodgeball'), Spot(BEATER, 30.5, 24.5)),
        opponents=(Spot(CHASER, 37.5, 15, is_steered=False), Spot(BEATER, 46, 11, ball='dodgeball'), Spot(BEATER, 47, 28.5, ball='dodgeball')),
    ),
    'move_ready_go': MoveScene(
        move='beater_ready_go',
        trainee=Spot(CHASER, 31, 21),
        own=(Spot(CHASER, 29.5, 23.5, ball='volleyball', is_steered=False), Spot(BEATER, 35.5, 14, ball='dodgeball'), Spot(BEATER, 33, 19.5, ball='dodgeball')),
        opponents=(Spot(BEATER, 41.5, 16.5, ball='dodgeball'), Spot(BEATER, 45, 21)),
    ),
    'move_unloaded_attack': MoveScene(
        move='beater_unloaded_attack',
        trainee=Spot(CHASER, 32, 21),
        own=(Spot(CHASER, 33.5, 20.5, ball='volleyball', is_steered=False), Spot(BEATER, 38.5, 15.5, ball='dodgeball'), Spot(BEATER, 36.5, 16.5, ball='dodgeball')),
        opponents=(Spot(BEATER, 44.5, 13.5, ball='dodgeball'), Spot(BEATER, 37.5, 19)),
    ),
    # the trainee carries the volleyball
    'move_own_ball': MoveScene(
        move='volleyball_block_drive',
        trainee=Spot(CHASER, 30, 15, ball='volleyball'),
        own=(Spot(CHASER, 31.5, 23), Spot(CHASER, 29, 29.5), Spot(KEEPER, 28.5, 18)),
        opponents=(*_HOOP_GUARDS, Spot(CHASER, 41, 13.5), Spot(KEEPER, 39, 14)),
    ),
}
# Nothing is asked for here: the scene of the shift, to look at the icon of the moves
MOVES_INTRO = 'moves_intro'
MOVE_SCENES[MOVES_INTRO] = MOVE_SCENES['move_shift']

DEFENCE_SCENES: Dict[str, DefenceScene] = {
    'defence_intro': DefenceScene('box'),
    'defence_hoop': DefenceScene('box', asks_for='hoop'),
    'defence_hoop_shown': DefenceScene('hoop'),
    'defence_box': DefenceScene('hoop', asks_for='box'),
    'defence_box_shown': DefenceScene('box'),
}

SEEKER_SCENES: Dict[str, SeekerScene] = {
    'seeker_intro': SeekerScene('seeker'),
    'seeker_in_attack': SeekerScene('seeker', asks_for='seeker_in_attack'),
    'seeker_in_attack_shown': SeekerScene('seeker_in_attack', is_own_attack=True),
    # in an attack, as only there the beaters change their place
    'seeker_volleyball': SeekerScene('seeker_in_attack', asks_for='volleyball', is_own_attack=True),
}


class TacticsScenes:
    """Mixin of TutorialDirector: stages MOVE_SCENES, DEFENCE_SCENES, SEEKER_SCENES and the high guard, and reports when they are completed."""

    def _place_spots(self, trainee: Spot, own: Tuple[Spot, ...], opponents: Tuple[Spot, ...]) -> Tuple[List[dict], List[Tuple[Spot, Player]]]:
        """
        Put everybody on their spots, the rest at the edge of the pitch. Returns the events of the role change of the
        trainee and the computer players of the spots. Dodgeballs nobody holds lie in a corner, out of the way.
        """
        events = self._swap_trainee_role(trainee.role)
        me = self.trainee
        self._strip_all_balls()
        for index, dodgeball in enumerate(self.state.dodgeballs):
            self._free_ball(dodgeball, 2 + index * 1.5, 31)
        placed = [(trainee, me)]
        used = set()
        for team, spots in ((me.team, own), (1 - me.team, opponents)):
            for spot in spots:
                player = self._cpu(team, spot.role, exclude=used)
                if player is not None:
                    used.add(player.id)
                    placed.append((spot, player))
        self._park_others(active_ids=used)
        dodgeballs = iter(self.state.dodgeballs)
        for spot, player in placed:
            x = spot.x if me.team == self.state.team_0 else self.state.boundaries_x[1] - spot.x
            self._teleport(player, x, spot.y)
            if spot.ball is not None:
                self._give_ball(player, self.state.volleyball if spot.ball == 'volleyball' else next(dodgeballs))
        return events, placed[1:]

    # ---- moves ----

    def _setup_move_scene(self) -> List[dict]:
        """Both teams wait for the trainee's request."""
        scene = MOVE_SCENES[self.scenario]
        events, placed = self._place_spots(scene.trainee, scene.own, scene.opponents)
        self._baseline['carrier_id'] = self.state.volleyball.holder_id
        self._set_ai('tactics', team=self.trainee.team, steered_ids=[player.id for spot, player in placed if spot.is_steered],
                     waits_for_request=True, accepted_move=None if self.scenario == MOVES_INTRO else scene.move)
        return events

    def _check_move_scene(self) -> List[dict]:
        """Progress when the move starts, success when it is over, whether it worked or not. Staged anew if it cannot start."""
        if self.scenario == MOVES_INTRO:
            return []
        computer_player = self.room.computer_player
        move = computer_player.requested_move
        if self._phase == 0:
            if move is not None:
                self._phase = 1
                return [self._progress('running')]
            if computer_player.is_request_dropped or self.state.volleyball.holder_id != self._baseline['carrier_id']:
                return self._retry()
        elif move.status != MoveStatus.RUNNING:
            computer_player.freeze()
            # no drive follows for a trainee who got past the defender, and one who throws ends the block as well
            has_worked = move.status == MoveStatus.SUCCESS or (
                self.scenario == 'move_own_ball' and move.end_reason in ('drive_not_startable', 'carrier_lost_ball'))
            return self._success('default' if has_worked else 'failed', stops_ai=False)
        return []

    # ---- defence ----

    def _setup_defence_scene(self) -> List[dict]:
        """Three opponents in front of the keeper zone, the middle one with the volleyball. The trainee is a beater and only watches."""
        scene = DEFENCE_SCENES[self.scenario]
        events, placed = self._place_spots(
            Spot(BEATER, 29, 16.5),
            own=(Spot(CHASER, 15, 13.75), Spot(CHASER, 15, 16.5), Spot(CHASER, 15, 19.25), Spot(KEEPER, 18, 16.5)),
            opponents=(Spot(CHASER, 23.5, 16.5, ball='volleyball', is_steered=False), Spot(CHASER, 25, 8, is_steered=False),
                       Spot(CHASER, 25, 25, is_steered=False)))
        # as if drawn by the computer: any tactic the trainee chooses then is a choice
        self._start_stroll(placed, box_defence_probability=float(scene.tactic == 'box'), waypoints=((23.5, 10), (23.5, 23)))
        return events

    def _check_defence_scene(self) -> List[dict]:
        """Success once the trainee has chosen the tactic the scene asks for. The scene goes on, to look at the tactic."""
        asks_for = DEFENCE_SCENES[self.scenario].asks_for
        if asks_for is not None and self.room.computer_player.defence_choice == asks_for:
            return self._success(stops_ai=False)
        return []

    def _setup_high_guard(self) -> List[dict]:
        """The trainee's team has two dodgeballs and the opponents have just won the volleyball. Both teams wait for the choice."""
        events, placed = self._place_spots(
            Spot(CHASER, 27, 24),
            own=(Spot(CHASER, 28, 9), Spot(CHASER, 26, 18), Spot(KEEPER, 20, 16.5),
                 Spot(BEATER, 25, 13, ball='dodgeball'), Spot(BEATER, 25, 20, ball='dodgeball')),
            opponents=(Spot(CHASER, 40, 16.5, ball='volleyball', is_steered=False), Spot(CHASER, 35, 8, is_steered=False),
                       Spot(CHASER, 35, 25, is_steered=False)))
        self._start_stroll(placed, choice='hoop', waits_for_tactic='high_guard', waypoints=((40, 13), (40, 20)))
        self._baseline['ticks'] = 0
        return events

    def _check_high_guard(self) -> List[dict]:
        """Progress when the trainee has chosen the high guard, success when the carrier is beaten or after HIGH_GUARD_SECONDS_REAL."""
        if self._phase == 0:
            if self.room.computer_player.defence_choice != 'high_guard':
                return []
            self._phase = 1
            return [self._progress('running')]
        self._baseline['ticks'] += 1
        carrier = self.state.get_player(self._baseline['carrier_id'])
        if carrier.is_knocked_out or self._baseline['ticks'] >= HIGH_GUARD_SECONDS_REAL * Config.FPS:
            self.room.computer_player.freeze()
            return self._success('beaten' if carrier.is_knocked_out else 'default', stops_ai=False)
        return []

    # ---- seeker phase ----

    def _setup_seeker_scene(self) -> List[dict]:
        """Seekers and flag runner in the middle, a loaded opponent beater comes for the own seeker, the volleyball is in front of the hoops of the defending team."""
        scene = SEEKER_SCENES[self.scenario]
        own_beaters = (Spot(BEATER, 26, 13, ball='dodgeball'), Spot(BEATER, 26, 20, ball='dodgeball'))
        opponent_beater = Spot(BEATER, 41, 19, ball='dodgeball')
        if scene.is_own_attack:
            events, placed = self._place_spots(
                Spot(CHASER, 33, 27),
                own=(Spot(CHASER, 38.5, 9, ball='volleyball', is_steered=False), Spot(CHASER, 36, 6, is_steered=False), Spot(KEEPER, 22, 16.5), *own_beaters),
                opponents=(*_HOOP_GUARDS, Spot(KEEPER, 42, 16.5), opponent_beater))
            waypoints = ((38.5, 7), (38.5, 11))
        else:
            events, placed = self._place_spots(
                Spot(CHASER, 21, 27),
                own=(Spot(CHASER, 15, 13.75), Spot(CHASER, 15, 19.25), Spot(KEEPER, 18, 16.5), *own_beaters),
                opponents=(Spot(CHASER, 21.5, 9, ball='volleyball', is_steered=False), Spot(CHASER, 24, 6, is_steered=False), opponent_beater))
            waypoints = ((21.5, 7), (21.5, 11))
        for team, x in ((self.trainee.team, 29.0), (1 - self.trainee.team, 34.0)):
            seeker = self._seeker(team)
            if seeker is not None:
                self._teleport(seeker, x if self.trainee.team == self.state.team_0 else self.state.boundaries_x[1] - x, 19)
                placed.append((Spot(PlayerRole.SEEKER, x, 19), seeker))
        self._start_stroll(placed, seeker_choice=scene.tactic, waypoints=waypoints)
        return events

    def _check_seeker_scene(self) -> List[dict]:
        """Success once the trainee has chosen the tactic the scene asks for. The scene goes on, to look at the tactic."""
        asks_for = SEEKER_SCENES[self.scenario].asks_for
        if asks_for is not None and self.room.computer_player.seeker_choice == asks_for:
            return self._success(stops_ai=False)
        return []

    def _start_stroll(self, placed: List[Tuple[Spot, Player]], waypoints: Tuple[Tuple[float, float], ...], **tactics) -> None:
        """Let the normal computer player steer the others while the volleyball carrier strolls along the waypoints."""
        carrier_id = self.state.volleyball.holder_id
        self._baseline['carrier_id'] = carrier_id
        if self.trainee.team != self.state.team_0:
            waypoints = tuple((self.state.boundaries_x[1] - x, y) for x, y in waypoints)
        self._set_ai('tactics', team=self.trainee.team, steered_ids=[player.id for spot, player in placed if spot.is_steered],
                     walker_id=carrier_id, waypoints=waypoints, **tactics)
