"""
Headless CPU-vs-CPU A/B benchmark for the computer player.

Each team is driven by its own ComputerPlayerOrchestrator built from Config.COMPUTER_PLAYER_KWARGS
deep-merged with an override (config A or B). Every seed is played twice with A and B on swapped
sides, so pitch side and team order do not bias the comparison. Each instance only steers its own
team, i.e. it treats the opponents like humans, which is the CPU-vs-human situation of a real game.
The instance of the defending team runs first, as defence runs before attack inside one orchestrator.

Reported per config: goal difference per game (mean +- standard error), goals per possession,
shots, passes, knockouts suffered, volleyball turnovers suffered by rule, move endings, and the
cost of make_move.

Skill mode (--skill-a and/or --skill-b): each game is driven by ONE shared orchestrator, like the live
server, built from config A with skill_levels = [level of team 0, level of team 1]. A and B then
only differ in the skill level of their team; --b is ignored and make_move is timed once for both.

Usage (from anywhere, with the q4a conda env):
    python tools/cpu_ab_benchmark.py --seeds 1-5 --ticks 6000 --a '{}' --b '{"box_defence_probability": 1}'
    python tools/cpu_ab_benchmark.py --b overrides.json --jobs 4
    python tools/cpu_ab_benchmark.py --skill-a high --skill-b low
    python tools/cpu_ab_benchmark.py --skill-b '{"aim_error_deg": 4}'
Overrides are JSON strings or paths to JSON files; a null value removes the key (e.g. to disable a move).
Skill levels are a level name (a key of skill_kwargs['levels']), a JSON dict of level fields merged
over the 'high' level, or a path to a JSON file holding either.
Relative file paths are relative to the repository root.
"""
import argparse
import copy
import itertools
import json
import logging
import math
import os
import random
import sys
import time
import uuid
from collections import Counter
from multiprocessing import Pool

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)
os.chdir(REPO_ROOT) # main.py mounts client/ relative to the working directory

# reproducible player ids, so set iteration orders and traces repeat per seed
_uuid_counter = itertools.count()
uuid.uuid4 = lambda: uuid.UUID(int=next(_uuid_counter))

import main
from config import Config
from core.game_logic.game_logic import GameLogic

ROLES = ['keeper', 'chaser', 'chaser', 'chaser', 'beater', 'beater'] # the room adds the seekers itself


def deep_merge(base: dict, override: dict) -> dict:
    """Merge `override` into a copy of `base`; nested dicts are merged, None removes the key."""
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if value is None:
            merged.pop(key, None)
        elif isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def load_override(text: str) -> dict:
    """JSON string or path to a JSON file."""
    if os.path.isfile(text):
        with open(text, encoding='utf-8') as file:
            return json.load(file)
    return json.loads(text)


def load_skill(text: str):
    """Skill level of a team: level name, JSON dict of level fields, or path to a JSON file holding either."""
    if os.path.isfile(text):
        with open(text, encoding='utf-8') as file:
            return json.load(file)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text # a bare word is a level name


def check_skill(level, levels: dict) -> None:
    """Raise ValueError unless `level` is a name in `levels` or a dict of the fields of a level."""
    if isinstance(level, str):
        if level not in levels:
            raise ValueError(f'unknown skill level {level!r}, expected one of {sorted(levels)} or a dict of level fields')
    elif isinstance(level, dict):
        fields = set().union(*(set(fields) for fields in levels.values()))
        unknown = sorted(set(level) - fields)
        if unknown:
            raise ValueError(f'unknown skill level fields {unknown}, expected some of {sorted(fields)}')
    else:
        raise ValueError(f'a skill level is a level name or a dict of level fields, not {level!r}')


class LogCounter(logging.Handler):
    """Counts the computer player log lines that matter for the comparison, per team."""

    def __init__(self, state):
        super().__init__(logging.INFO)
        self.state = state
        self.counts = Counter() # (team, key) -> count
        self.acting_team = None # team of the orchestrator deciding now, which also follows the high guard of the other team; None: one for both
        self.pending_throw = None # (kind, team, score at the throw) of the last pass/shot until its outcome is known

    def _player_team(self, player_id):
        player = self.state.players.get(player_id)
        return player.team if player is not None else None

    def emit(self, record):
        """Recognise a log line by the start of its unformatted message: renaming those messages breaks the counts."""
        msg, args = record.msg, record.args
        if msg.startswith('Scoring on hoop'):
            hoop = self.state.hoops.get(args[0])
            if hoop is not None:
                self.counts[(1 - hoop.team, 'shots')] += 1
                self.pending_throw = ('shot', 1 - hoop.team, list(self.state.score))
        elif msg.startswith('Passing from player'):
            self.counts[(self._player_team(args[0]), 'passes')] += 1
            self.pending_throw = ('pass', self._player_team(args[0]), list(self.state.score))
        elif msg.startswith('VolleyballShift pass') or msg.startswith('VolleyballDrive pass'):
            self.counts[(self._player_team(args[1]), 'passes')] += 1
            self.pending_throw = ('pass', self._player_team(args[1]), list(self.state.score))
        elif msg.startswith('Cherry pick by beater'):
            self.counts[(self._player_team(args[0]), 'cherry picks')] += 1
        elif msg.startswith('Beater %s protects carrier'):
            self.counts[(self._player_team(args[0]), 'carrier protections')] += 1
        elif msg.startswith('Pass and fetch ended'):
            self.counts[(args[0], f'pass and fetch:{args[1]}')] += 1
        elif msg.startswith('High guard') and self.acting_team in (None, args[0]):
            self.counts[(args[0], f'high guard ended:{args[1]}' if msg.startswith('High guard ended') else 'high guard started')] += 1
        elif msg.startswith('Move ended'):
            name, team, status, reason = args[:4]
            self.counts[(team, f'move {name}:{status}:{reason}')] += 1


def play(seed: int, ticks: int, configs: dict, a_team: int, skill: dict = None) -> dict:
    """
    One game; label 'A' plays `a_team`, 'B' the other team. Returns counters keyed by label.

    Args:
        seed: Seed of the random stream of the game.
        ticks: Maximum number of game ticks.
        configs: Label -> orchestrator kwargs. Without `skill`, each team gets its own orchestrator
            built from the config of its label; with `skill` only configs['A'] is used.
        a_team: Team (0 or 1) played by label 'A'.
        skill: None, or label -> skill level (level name or dict of level fields, 'high' if missing).
            Then one shared orchestrator built from configs['A'] steers both teams, like the live
            server, with the skill level of each team's label.

    Returns:
        'seed', 'a_team', 'result' (label -> Counter), 'times' (make_move ms per call, keyed by
        label or by 'shared' in the skill mode) and 'ticks' (game ticks played).
    """
    global _uuid_counter
    _uuid_counter = itertools.count()
    random.seed(seed)
    room = main.GameRoom('benchmark', '', 'benchmark', 'benchmark')
    for team in (0, 1):
        for role in ROLES:
            room.add_cpu_player(team, role)
    room.game_started = True
    room.game_logic = GameLogic(room.game_state, log_level=logging.CRITICAL)
    state = room.game_state

    counter = LogCounter(state)
    cp_logger = logging.getLogger('computer_player')
    cp_logger.handlers = [counter]
    cp_logger.propagate = False
    label_of_team = {a_team: 'A', 1 - a_team: 'B'}
    if skill is None:
        # all players incl. the room's seekers, as the server hands every not human controlled player to the CPU
        team_ids = {team: [pid for pid in room.get_cpu_controlled_player_ids() if state.players[pid].team == team] for team in (0, 1)}
        controllers = {
            team: room.computer_player_class(room.game_logic, computer_player_log_level=logging.INFO, **configs[label_of_team[team]])
            for team in (0, 1)
        }
        times = {label: [] for label in ('A', 'B')}
    else:
        shared_kwargs = dict(configs['A'], skill_levels=[skill.get(label_of_team[team], 'high') for team in (0, 1)])
        shared_controller = room.computer_player_class(room.game_logic, computer_player_log_level=logging.INFO, **shared_kwargs)
        times = {'shared': []}

    dt = 1 / Config.FPS * Config.GAME_TIME_TO_REAL_TIME_RATIO
    result = {label: Counter() for label in ('A', 'B')}
    knocked = {pid: False for pid in state.players}
    previous_possession = None
    ticks_played = 0
    for tick in range(ticks):
        if state.is_game_over:
            break
        ticks_played += 1
        room.game_logic.update(dt)
        for announcement in room.game_logic.penalty_logic.pop_announcements():
            if announcement.get('type') != 'penalty_turnover':
                continue
            volleyball = state.volleyball
            if 'volleyball' in announcement['balls'] or announcement['rule'] in ('stalled_volleyball', 'delay_of_game'):
                # the receiver may have picked the volleyball up within the same update already
                receiver_id = volleyball.turnover_to_player
                receiving_team = state.players[receiver_id].team if receiver_id is not None else volleyball.possession_team
                if receiving_team is None:
                    result['A'][f'other penalty {announcement["rule"]} (unattributed)'] += 1
                else:
                    result[label_of_team[1 - receiving_team]][f'turnover {announcement["rule"]}'] += 1
            else:
                result['A'][f'other penalty {announcement["rule"]} (both)'] += 1
        for pid, player in state.players.items():
            if player.is_knocked_out and not knocked[pid]:
                result[label_of_team[player.team]][f'knocked out {player.role.value}'] += 1
            knocked[pid] = player.is_knocked_out
        if counter.pending_throw is not None:
            # outcome of the last pass/shot: goal, caught by the own team, intercepted by the opponents, or other (dead, penalty)
            kind, team, score = counter.pending_throw
            volleyball = state.volleyball
            outcome = None
            if state.score[team] > score[team]:
                outcome = 'goal'
            elif volleyball.holder_id in state.throw_charges:
                pass # the throw is still being charged
            elif volleyball.holder_id is not None:
                outcome = 'own' if state.players[volleyball.holder_id].team == team else 'intercepted'
            elif volleyball.is_dead or volleyball.turnover_to_player is not None or volleyball.inbounder is not None:
                outcome = 'other'
            if outcome is not None:
                result[label_of_team[team]][f'{kind} {outcome}'] += 1
                counter.pending_throw = None
        possession = state.volleyball.possession_team
        if possession is not None and possession != previous_possession:
            result[label_of_team[possession]]['possessions'] += 1
            previous_possession = possession
        if tick % Config.COMPUTER_PLAYER_TICK_RATE == 0:
            if skill is None:
                # the defending team first, like defence before attack within one orchestrator
                first = 1 - possession if possession is not None else 0
                for team in (first, 1 - first):
                    counter.acting_team = team
                    start = time.perf_counter_ns()
                    controllers[team].make_move(dt * Config.COMPUTER_PLAYER_TICK_RATE, team_ids[team])
                    times[label_of_team[team]].append((time.perf_counter_ns() - start) / 1e6)
            else:
                # like the game loop of the server: all CPU driven players at once, the ids recomputed every CPU tick
                start = time.perf_counter_ns()
                shared_controller.make_move(dt * Config.COMPUTER_PLAYER_TICK_RATE, room.get_cpu_controlled_player_ids())
                times['shared'].append((time.perf_counter_ns() - start) / 1e6)
    if state.flag_catched_team is not None:
        result[label_of_team[state.flag_catched_team]]['flag catches'] += 1
    for team in (0, 1):
        label = label_of_team[team]
        result[label]['goals for'] += state.score[team]
        result[label]['goals against'] += state.score[1 - team]
    for (team, key), count in counter.counts.items():
        if team in label_of_team:
            result[label_of_team[team]][key] += count
    return {'seed': seed, 'a_team': a_team, 'result': result, 'times': times, 'ticks': ticks_played}


def _play_job(job):
    """play() with its arguments as one tuple, for Pool.map."""
    return play(*job)


def parse_seeds(text: str):
    """Seeds from e.g. '1-5' or '1,3,7-9' (ranges include both ends)."""
    seeds = []
    for part in text.split(','):
        if '-' in part:
            low, high = part.split('-')
            seeds += range(int(low), int(high) + 1)
        else:
            seeds.append(int(part))
    return seeds


def percentile(values, q):
    """Value at the quantile `q` (0-1) of the sorted values, without interpolation."""
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))]


def main_cli():
    """Parse the arguments, play every seed on both sides and print the comparison."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--a', default='{}', help='override of config A (JSON or file)')
    parser.add_argument('--b', default='{}', help='override of config B (JSON or file)')
    parser.add_argument('--seeds', default='1-3')
    parser.add_argument('--ticks', type=int, default=6000)
    parser.add_argument('--jobs', type=int, default=1, help='parallel processes (timings get noisier)')
    parser.add_argument('--skill-a', default=None, help="skill level of A's team (level name, JSON dict of level fields or file); "
                        "giving --skill-a or --skill-b switches to one shared orchestrator per game, the other one defaults to 'high'")
    parser.add_argument('--skill-b', default=None, help="skill level of B's team, see --skill-a")
    args = parser.parse_args()

    configs = {label: deep_merge(Config.COMPUTER_PLAYER_KWARGS, load_override(text)) for label, text in (('A', args.a), ('B', args.b))}
    skill = None
    if args.skill_a is not None or args.skill_b is not None:
        skill = {label: load_skill(text) if text is not None else 'high' for label, text in (('A', args.skill_a), ('B', args.skill_b))}
        for level in skill.values():
            try:
                check_skill(level, configs['A'].get('skill_kwargs', {}).get('levels', {}))
            except ValueError as error:
                parser.error(str(error))
        if load_override(args.b):
            print('warning: --b is ignored in the skill mode, the shared orchestrator is built from config A (--a)', file=sys.stderr)
        print(f'skill mode, one shared orchestrator per game: A = {json.dumps(skill["A"])}, B = {json.dumps(skill["B"])}')
    jobs = [(seed, args.ticks, configs, a_team, skill) for seed in parse_seeds(args.seeds) for a_team in (0, 1)]
    if args.jobs > 1:
        with Pool(args.jobs) as pool:
            games = pool.map(_play_job, jobs)
    else:
        games = [_play_job(job) for job in jobs]

    totals = {label: Counter() for label in ('A', 'B')}
    times = {} # label, or 'shared' in the skill mode -> make_move ms per call
    diffs = []
    for game in games:
        a, b = game['result']['A'], game['result']['B']
        diffs.append(a['goals for'] - b['goals for'])
        print(f"seed {game['seed']} A=team{game['a_team']}: A {a['goals for']} - {b['goals for']} B")
        for label in ('A', 'B'):
            totals[label].update(game['result'][label])
        for key, ms in game['times'].items():
            times.setdefault(key, []).extend(ms)

    def make_move_line(ms):
        return f'make_move: mean {sum(ms)/len(ms):.3f} ms  p95 {percentile(ms, .95):.3f}  p99 {percentile(ms, .99):.3f}  max {max(ms):.3f}'

    n = len(diffs)
    mean = sum(diffs) / n
    stderr = math.sqrt(sum((d - mean) ** 2 for d in diffs) / (n - 1) / n) if n > 1 else float('nan')
    wins, draws = sum(d > 0 for d in diffs), sum(d == 0 for d in diffs)
    print(f'\ngames {n}: goal difference A-B per game {mean:+.2f} +- {stderr:.2f} (stderr); A wins {wins}, draws {draws}, losses {n - wins - draws}')
    if times.get('shared'):
        print(f'{make_move_line(times["shared"])}  (one call for both teams)')
    for label in ('A', 'B'):
        t = totals[label]
        per_possession = t['goals for'] / t['possessions'] if t['possessions'] else float('nan')
        conversion = t['goals for'] / t['shots'] if t['shots'] else float('nan')
        print(f'\n[{label}] goals {t["goals for"]}, possessions {t["possessions"]}, goals/possession {per_possession:.3f}, '
              f'shots {t["shots"]}, goals/shot {conversion:.2f}, passes {t["passes"]}, cherry picks {t["cherry picks"]}, carrier protections {t["carrier protections"]}, flag catches {t["flag catches"]}')
        print(f'    passes: own {t["pass own"]}, intercepted {t["pass intercepted"]}, goal {t["pass goal"]}, other {t["pass other"]}; '
              f'shots: goal {t["shot goal"]}, intercepted {t["shot intercepted"]}, own {t["shot own"]}, other {t["shot other"]}')
        if times.get(label):
            print(f'    {make_move_line(times[label])}')
        for key in sorted(t):
            if key.startswith(('knocked out', 'turnover', 'other penalty')):
                print(f'    {key}: {t[key]}')
        for key in sorted(t):
            if key.startswith('move '):
                print(f'    {key[5:]}: {t[key]}')
        for key in sorted(t):
            if key.startswith(('pass and fetch', 'high guard')):
                print(f'    {key}: {t[key]}')


if __name__ == '__main__':
    main_cli()
