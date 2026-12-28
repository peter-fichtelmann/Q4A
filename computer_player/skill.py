"""
Skill levels of the computer players: one TeamSkill per team, which the deciding components look up by the
team of the acting player. Configured by 'skill_kwargs' in Config.COMPUTER_PLAYER_KWARGS.
"""
import math
import random
from typing import Dict, Hashable, List, Optional, Tuple, Union

from core.entities import Vector2


LevelSpec = Union[str, Dict] # a level name, or a dict of level fields that replace those of 'high'

# a team without any handicap; the fallback when no levels are configured
HIGH_LEVEL = {'noise_scale': 0.0, 'dodge_probability': 1.0, 'aim_error_deg': 0.0, 'reaction_time': 0.0, 'anticipation': True,
              'defence_delay': 0.0, 'beat_probability': 1.0, 'tackle_probability': 1.0, 'guard_angle_error_deg': 0.0,
              'high_guard_throw_distance': 4.0, 'high_guard_mark_distance': 1.0}


class TeamSkill:
    """
    Skill level of one team's computer players: how they differ from the computer player without any handicap ('high').

    Decision noise (`noisy` / `noise`): only the variables named in `decision_noise` can get noise, an unknown
        name raises a KeyError (without any `decision_noise` nothing gets noise). The noise has the standard deviation `decision_noise[name] * noise_scale` in the
        unit of the variable and is meant for the comparison with a threshold only; aim, motion estimates and
        rule checks keep the exact value. One draw per (variable, key) is held for about `noise_hold_time`
        game seconds: a computer player checks a decision every step, so with a new draw per check the first
        lucky draw would trigger the action and the noise would mostly make it act early, instead of
        misjudging a situation in both directions for a while.
    Reactions (`reacted`): a chance is taken once its condition has held for `reaction_time` game seconds without a break.
    Dodging (`dodges`): each opponent dodgeball throw that would hit a player is sidestepped with
        `dodge_probability`, decided once per player and throw.
    Aim (`aim`): throws are rotated by a normally distributed angle error with `aim_error_deg` standard deviation.
    Anticipation (`anticipation`): whether the team plays against where a pass in flight will be caught.
    Late defence (`defence_delay`): the defence sees the volleyball where it was this many game seconds ago (DefenceView).
        Unlike with `reaction_time`, the team does not hesitate, it acts on old information.
    Beats and tackles (`beats`, `tackles`): a beater throws at a volleyball holder in range with `beat_probability`, a
        chaser/keeper tackles the holder on contact with `tackle_probability`. One draw per (player, holder) is
        held for about `chance_hold_time` game seconds, for the same reason as the noise.
    Hoop guarding (`guard_angle_error`): hoop chasers take the direction from their hoop to the volleyball wrong by a
        held angle with `guard_angle_error_deg` standard deviation. So do the guards of the high guard with the passing lane.
    High guard (`high_guard_throw_distance`, `high_guard_mark_distance`): how close the beaters get to the volleyball carrier
        before they throw, and how close the guards stay to their opponents. Values of the tactic, also at 'high'.

    With the values of 'high' no random number is drawn and nothing is stored, so the computer player
    behaves exactly as without skill levels. The random numbers come from an own generator per team, seeded
    from the global one at the first draw.
    """
    def __init__(self,
                 level: LevelSpec = 'high',
                 levels: Optional[Dict[str, Dict]] = None, # level name -> level fields
                 decision_noise: Optional[Dict[str, float]] = None, # variable name -> standard deviation at noise_scale 1
                 noise_hold_time: float = 2.0, # game seconds
                 chance_hold_time: float = 4.5, # game seconds, for `beats` and `tackles`
                 ):
        """Store the level table and the noise whitelist, and set the level."""
        self.levels = levels or {'high': HIGH_LEVEL}
        self.decision_noise = dict(decision_noise or {})
        self.noise_hold_time = noise_hold_time
        self.chance_hold_time = chance_hold_time
        self.game_time = 0.0
        self._step = 0.0 # game seconds between the last two steps
        self._rng: Optional[random.Random] = None
        self.set_level(level)

    def set_level(self, level: LevelSpec) -> None:
        """
        Set the level: a name of the level table, or a dict of level fields that replace those of 'high'.
        Drops the held noise, chances, reactions and dodge decisions. Raises a KeyError for an unknown level name and
        a ValueError for unknown level fields or noise variables.
        """
        if isinstance(level, str):
            fields = dict(self.levels[level])
            self.level_name = level
        else:
            fields = {**self.levels.get('high', HIGH_LEVEL), **level}
            self.level_name = 'custom'
        unknown = set(fields) - set(HIGH_LEVEL)
        if unknown:
            raise ValueError(f"unknown skill level fields {sorted(unknown)}")
        fields = {**HIGH_LEVEL, **fields}
        noise_scale = fields['noise_scale']
        if isinstance(noise_scale, dict):
            unknown = set(noise_scale) - set(self.decision_noise)
            if unknown:
                raise ValueError(f"noise_scale for unknown decision variables {sorted(unknown)}")
            self._sigma = {name: sigma * noise_scale.get(name, 0.0) for name, sigma in self.decision_noise.items()}
        else:
            self._sigma = {name: sigma * noise_scale for name, sigma in self.decision_noise.items()}
        self.dodge_probability: float = fields['dodge_probability']
        self.aim_error: float = math.radians(fields['aim_error_deg'])
        self.reaction_time: float = fields['reaction_time']
        self.anticipation: bool = bool(fields['anticipation'])
        self.defence_delay: float = fields['defence_delay']
        self.beat_probability: float = fields['beat_probability']
        self.tackle_probability: float = fields['tackle_probability']
        self.high_guard_throw_distance: float = fields['high_guard_throw_distance']
        self.high_guard_mark_distance: float = fields['high_guard_mark_distance']
        self._guard_angle_sigma: float = math.radians(fields['guard_angle_error_deg'])
        self._held_chances: Dict[Tuple[str, Hashable], Tuple[bool, float]] = {} # (name, key) -> (decision, game time it expires)
        self._held_noise: Dict[Tuple[str, Hashable], Tuple[float, float]] = {} # (variable, key) -> (standard normal draw, game time it expires)
        self._reactions: Dict[Tuple[str, Hashable], Tuple[float, float]] = {} # (name, key) -> (game time the condition became true, game time of the last check)
        self._dodge_decisions: Dict[Tuple[str, str], bool] = {} # (player id, dodgeball id) -> dodge this throw

    def begin_step(self, game_time: float) -> None:
        """Start a computer player step at `game_time` (game seconds) and forget what has expired."""
        self._step = game_time - self.game_time
        self.game_time = game_time
        if self._held_noise:
            self._held_noise = {key: entry for key, entry in self._held_noise.items() if entry[1] > game_time}
        if self._held_chances:
            self._held_chances = {key: entry for key, entry in self._held_chances.items() if entry[1] > game_time}
        if self._reactions:
            oldest_check = game_time - 1.5 * self._step # checked in the previous step
            self._reactions = {key: entry for key, entry in self._reactions.items() if entry[1] >= oldest_check}

    def _random(self) -> random.Random:
        """The team's own random number generator, seeded from the global one at the first draw."""
        if self._rng is None:
            self._rng = random.Random(random.getrandbits(64))
        return self._rng

    # ---- decision noise ----

    def noise(self, name: str, key: Hashable) -> float:
        """Held noise of the decision variable `name` for `key` (e.g. player and target id), 0 without noise."""
        sigma = self._sigma.get(name)
        if sigma is None:
            if self.decision_noise: # a typo or a variable missing in the whitelist
                raise KeyError(f"{name!r} is not a decision variable of skill_kwargs['decision_noise']")
            return 0.0 # no whitelist at all (a component built without skill levels): nothing gets noise
        if sigma == 0:
            return 0.0
        return sigma * self._held_normal(name, key)

    def _held_normal(self, name: str, key: Hashable) -> float:
        """Standard normal draw for (`name`, `key`), held for about `noise_hold_time`."""
        held_key = (name, key)
        entry = self._held_noise.get(held_key)
        if entry is None or entry[1] <= self.game_time:
            rng = self._random()
            entry = (rng.gauss(0.0, 1.0), self.game_time + self.noise_hold_time * rng.uniform(0.75, 1.25))
            self._held_noise[held_key] = entry
        return entry[0]

    def noisy(self, name: str, value: float, key: Hashable) -> float:
        """`value` of the decision variable `name` as the team judges it: plus the held noise for `key`."""
        noise = self.noise(name, key)
        return value + noise if noise else value

    # ---- reactions ----

    def reacted(self, name: str, key: Hashable, condition: bool) -> bool:
        """
        Whether the team acts on `condition` now: once it has been true in every step for `reaction_time`
        game seconds. Has to be called every step; a step without a call starts the time again.
        """
        if self.reaction_time <= 0:
            return condition
        reaction_key = (name, key)
        if not condition:
            self._reactions.pop(reaction_key, None)
            return False
        entry = self._reactions.get(reaction_key)
        if entry is None or entry[1] < self.game_time - 1.5 * self._step:
            since = self.game_time
        else:
            since = entry[0]
        self._reactions[reaction_key] = (since, self.game_time)
        return self.game_time - since >= self.reaction_time - 1e-6

    # ---- dodging ----

    def dodges(self, player_id: str, dodgeball_id: str) -> bool:
        """Whether the player sidesteps this throw of the dodgeball; decided at the first call and kept until `forget_dodgeballs`."""
        if self.dodge_probability >= 1:
            return True
        if self.dodge_probability <= 0:
            return False
        key = (player_id, dodgeball_id)
        decision = self._dodge_decisions.get(key)
        if decision is None:
            decision = self._random().random() < self.dodge_probability
            self._dodge_decisions[key] = decision
        return decision

    def forget_dodgeballs(self, flying_dodgeball_ids) -> None:
        """Drop the dodge decisions for dodgeballs that are not flying at the team anymore, so the next throw is decided anew."""
        if self._dodge_decisions:
            self._dodge_decisions = {key: decision for key, decision in self._dodge_decisions.items() if key[1] in flying_dodgeball_ids}

    # ---- defence ----

    def _held_chance(self, name: str, key: Hashable, probability: float) -> bool:
        """Whether a chance with `probability` comes true for `key`, held for about `chance_hold_time`; no draw at 0 or 1."""
        if probability >= 1:
            return True
        if probability <= 0:
            return False
        held_key = (name, key)
        entry = self._held_chances.get(held_key)
        if entry is None or entry[1] <= self.game_time:
            rng = self._random()
            entry = (rng.random() < probability, self.game_time + self.chance_hold_time * rng.uniform(0.75, 1.25))
            self._held_chances[held_key] = entry
        return entry[0]

    def beats(self, beater_id: str, holder_id: str) -> bool:
        """Whether the beater throws at the volleyball holder in its range."""
        return self._held_chance('beat', (beater_id, holder_id), self.beat_probability)

    def tackles(self, player_id: str, holder_id: str) -> bool:
        """Whether the chaser/keeper tackles the volleyball holder on contact."""
        return self._held_chance('tackle', (player_id, holder_id), self.tackle_probability)

    def guard_angle_error(self, chaser_id: str) -> float:
        """Radians by which the hoop chaser currently takes the direction from its hoop to the volleyball wrong."""
        if self._guard_angle_sigma <= 0:
            return 0.0
        return self._guard_angle_sigma * self._held_normal('guard_angle', chaser_id)

    # ---- aim ----

    def aim(self, direction: Vector2) -> Vector2:
        """`direction` of a throw with the team's angle error (same magnitude); `direction` itself without aim error."""
        if self.aim_error <= 0:
            return direction
        angle = self._random().gauss(0.0, self.aim_error)
        cos_angle, sin_angle = math.cos(angle), math.sin(angle)
        return Vector2(direction.x * cos_angle - direction.y * sin_angle, direction.x * sin_angle + direction.y * cos_angle)


def build_team_skills(skill_levels: Optional[List[LevelSpec]] = None, skill_kwargs: Optional[Dict] = None) -> Dict[int, TeamSkill]:
    """One TeamSkill per team from the level of team 0 and team 1 (None: 'high' for both) and the 'skill_kwargs' config."""
    skill_kwargs = skill_kwargs or {}
    skill_levels = skill_levels or ['high', 'high']
    return {team: TeamSkill(skill_levels[team], **skill_kwargs) for team in (0, 1)}


# Without skill levels: both teams 'high'. TeamSkill keeps no state at 'high', so this is shared by all components built without levels.
DEFAULT_SKILLS: Dict[int, TeamSkill] = {0: TeamSkill(), 1: TeamSkill()}
