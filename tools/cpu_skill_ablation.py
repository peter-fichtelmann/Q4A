"""
Ablation of the computer player skill levels: which part of a level costs how many goals.

Runs a fixed matrix of pairings through cpu_ab_benchmark.play in its skill mode, i.e. every game is
driven by one shared orchestrator, like the live server, and the two teams only differ in their skill
level. Every seed is played twice with swapped sides. The level values are read from
Config.COMPUTER_PLAYER_KWARGS['skill_kwargs'] (after --config), nothing is hardcoded here.

Pairings (A vs B, the goal difference is always A minus B):
    floor:high-high         noise floor, both teams at 'high'. The swapped-side game of a seed is then the same game
                            with the labels exchanged, so the mean is 0 by construction and only its standard error
                            (the spread of the goal difference between equal teams) is the yardstick
    ladder:<a>-<b>          high vs medium, medium vs low, high vs low
    one-low:<field>         high vs high with only <field> at its 'low' value
    one-medium:<field>      high vs high with only <field> at its 'medium' value
    restore:<field>         leave one out against low: (low with <field> restored to its 'high' value) vs low,
                            so the goal difference is "restored minus low", positive = restoring the field helps
    decision:<variable>     high vs high with the decision noise of only <variable> (noise_scale {variable: 1.0})
Pairings whose two sides are equal are skipped (e.g. one-medium:anticipation).

Usage (from anywhere, with the q4a conda env):
    python tools/cpu_skill_ablation.py                                   # everything, seeds 1-10
    python tools/cpu_skill_ablation.py --only ladder,floor --seeds 1-30
    python tools/cpu_skill_ablation.py --only one-low --seeds 1-30 --json one_low.json
    python tools/cpu_skill_ablation.py --seeds 1-30 --merge first.json --json all.json   # only plays what first.json lacks
    python tools/cpu_skill_ablation.py --seeds none --merge a.json b.json                # table of merged runs only
Relative file paths, also of --json, are relative to the repository root.
"""
import argparse
import json
import math
import os
import sys
import time
from collections import Counter
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cpu_ab_benchmark as bench
from config import Config

KNOCKOUT_ROLES = ('beater', 'chaser', 'keeper') # the split shown in the table, the sum covers every role


def build_pairings(skill_kwargs: dict) -> list:
    """The pairing matrix as dicts with 'name', 'group', 'a', 'b' (skill levels) and their labels."""
    levels = skill_kwargs['levels']
    high, medium, low = levels['high'], levels['medium'], levels['low']
    pairings = []

    def add(group, name, a, b, a_label, b_label):
        pairings.append({'name': name, 'group': group, 'a': a, 'b': b, 'a_label': a_label, 'b_label': b_label})

    add('floor', 'floor:high-high', 'high', 'high', 'high', 'high')
    for a, b in (('high', 'medium'), ('medium', 'low'), ('high', 'low')):
        add('ladder', f'ladder:{a}-{b}', a, b, a, b)
    for value_level in ('low', 'medium'):
        for field in high:
            value = levels[value_level][field]
            if value != high[field]:
                add(f'one-{value_level}', f'one-{value_level}:{field}', 'high', {field: value}, 'high', f'high+{field}={value}')
    for field in high:
        if low[field] != high[field]:
            add('restore', f'restore:{field}', dict(low, **{field: high[field]}), 'low', f'low+{field}={high[field]}', 'low')
    for variable in skill_kwargs['decision_noise']:
        add('decision', f'decision:{variable}', 'high', {'noise_scale': {variable: 1.0}}, 'high', f'high+noise[{variable}]=1.0')
    return pairings


def _play_job(job):
    """One game of a pairing; top-level so it can be sent to a process of the Pool."""
    name, seed, ticks, config, a_team, skill = job
    start = time.perf_counter()
    game = bench.play(seed, ticks, {'A': config, 'B': config}, a_team, skill=skill)
    ms = game['times'].get('shared', [])
    return name, {
        'seed': seed,
        'a_team': a_team,
        'ticks': game['ticks'],
        'result': {label: dict(counter) for label, counter in game['result'].items()},
        'make_move_ms_sum': sum(ms),
        'make_move_calls': len(ms),
        'seconds': time.perf_counter() - start,
    }


def _ratio(numerator, denominator):
    """The quotient, or None for a denominator of 0."""
    return numerator / denominator if denominator else None


def side_metrics(totals: Counter, n: int) -> dict:
    """Per game and per attempt figures of one side from its summed counters over `n` games."""
    passes = totals['pass own'] + totals['pass intercepted'] + totals['pass goal'] + totals['pass other']
    turnovers = {key[len('turnover '):]: count for key, count in totals.items() if key.startswith('turnover ')}
    metrics = {
        'goals_per_game': totals['goals for'] / n,
        'goals_per_possession': _ratio(totals['goals for'], totals['possessions']),
        'shots_per_game': totals['shots'] / n,
        'goals_per_shot': _ratio(totals['goals for'], totals['shots']), # like cpu_ab_benchmark
        'pass_intercepted_share': _ratio(totals['pass intercepted'], passes),
        'knockouts_per_game': sum(count for key, count in totals.items() if key.startswith('knocked out ')) / n,
        'turnovers_per_game': sum(turnovers.values()) / n,
        'turnovers_by_rule_per_game': {rule: count / n for rule, count in sorted(turnovers.items())},
    }
    for role in KNOCKOUT_ROLES:
        metrics[f'knockouts_{role}_per_game'] = totals[f'knocked out {role}'] / n
    return metrics


def aggregate(games: list) -> dict:
    """Aggregate of the games of one pairing, everything from the perspective A minus B."""
    games = sorted(games, key=lambda game: (game['seed'], game['a_team']))
    n = len(games)
    totals = {label: Counter() for label in ('A', 'B')}
    for game in games:
        for label in ('A', 'B'):
            totals[label].update(game['result'][label])
    diffs = [game['result']['A'].get('goals for', 0) - game['result']['B'].get('goals for', 0) for game in games]
    mean = sum(diffs) / n
    stderr = math.sqrt(sum((diff - mean) ** 2 for diff in diffs) / (n - 1) / n) if n > 1 else None
    wins, draws = sum(diff > 0 for diff in diffs), sum(diff == 0 for diff in diffs)
    # penalties without a volleyball turnover cannot be attributed to a side (the benchmark books them under A)
    other_penalties = {}
    for label in ('A', 'B'):
        for key, count in totals[label].items():
            if key.startswith('other penalty '):
                other_penalties[key[len('other penalty '):]] = other_penalties.get(key[len('other penalty '):], 0) + count
    return {
        'games': n,
        'goal_diffs': [{'seed': game['seed'], 'a_team': game['a_team'], 'diff': diff} for game, diff in zip(games, diffs)],
        'goal_diff_mean': mean,
        'goal_diff_stderr': stderr,
        'wins': wins, 'draws': draws, 'losses': n - wins - draws,
        'A': side_metrics(totals['A'], n),
        'B': side_metrics(totals['B'], n),
        'other_penalties_per_game': sum(other_penalties.values()) / n,
        'other_penalties_by_rule_per_game': {rule: count / n for rule, count in sorted(other_penalties.items())},
        'totals': {label: dict(sorted(totals[label].items())) for label in ('A', 'B')},
    }


def _fmt(value, spec):
    """`value` in the format `spec`, '-' for None."""
    return '-' if value is None else format(value, spec)


def _goal_diff_text(agg: dict) -> str:
    """Goal difference per game as 'mean +-standard error'."""
    return f'{agg["goal_diff_mean"]:+.2f} +-{_fmt(agg["goal_diff_stderr"], ".2f")}'


def _separable(agg: dict) -> bool:
    """Whether the goal difference is at least 2 standard errors away from 0."""
    return agg['goal_diff_stderr'] is not None and abs(agg['goal_diff_mean']) >= 2 * agg['goal_diff_stderr']


def print_table(pairings: list, aggregates: dict) -> None:
    """Two lines per pairing: side A with the pairing figures, side B with the levels of both sides."""
    shown = [pairing for pairing in pairings if pairing['name'] in aggregates]
    width = max([len('pairing / levels A vs B')] + [len(pairing['name']) for pairing in shown]
                + [len(f'  {pairing["a_label"]} vs {pairing["b_label"]}') for pairing in shown])
    row = '{first:<{width}} {n:>4} {diff:>13} {sep:1} {wdl:>9}  {side:1} {gl:>5} {glpos:>6} {sh:>5} {glsh:>5} {inter:>5} {ko:>5} {split:>14} {to:>5} {pen:>5}'
    header = row.format(first='pairing / levels A vs B', width=width, n='n', diff='GD/game A-B', sep='', wdl='A W/D/L', side='',
                        gl='gl/g', glpos='gl/pos', sh='sh/g', glsh='gl/sh', inter='int%', ko='KO/g', split='bt/ch/kp', to='TO/g', pen='pen/g')
    print(header)
    print('-' * len(header))
    for pairing in shown:
        agg = aggregates[pairing['name']]
        for side in ('A', 'B'):
            metrics = agg[side]
            share = metrics['pass_intercepted_share']
            first_line = side == 'A'
            print(row.format(
                first=pairing['name'] if first_line else f'  {pairing["a_label"]} vs {pairing["b_label"]}', width=width,
                n=agg['games'] if first_line else '',
                diff=_goal_diff_text(agg) if first_line else '',
                sep=('' if _separable(agg) else '~') if first_line else '',
                wdl=f'{agg["wins"]}/{agg["draws"]}/{agg["losses"]}' if first_line else '',
                side=side,
                gl=_fmt(metrics['goals_per_game'], '.2f'),
                glpos=_fmt(metrics['goals_per_possession'], '.3f'),
                sh=_fmt(metrics['shots_per_game'], '.2f'),
                glsh=_fmt(metrics['goals_per_shot'], '.2f'),
                inter=_fmt(None if share is None else 100 * share, '.1f'),
                ko=_fmt(metrics['knockouts_per_game'], '.2f'),
                split='/'.join(_fmt(metrics[f'knockouts_{role}_per_game'], '.1f') for role in KNOCKOUT_ROLES),
                to=_fmt(metrics['turnovers_per_game'], '.2f'),
                pen=_fmt(agg['other_penalties_per_game'], '.2f') if first_line else '',
            ).rstrip())
    print('\nGD/game A-B: goal difference per game, mean +- standard error; ~ = |mean| < 2 * stderr, not separable from 0.')
    print('gl/g goals per game, gl/pos goals per possession, sh/g shots per game, gl/sh goals per shot, '
          'int% share of the passes intercepted,\nKO/g knockouts suffered per game (all roles) and split beater/chaser/keeper, '
          'TO/g volleyball turnovers suffered by rule per game,\npen/g other penalties per game (not attributable to a side, once per pairing).')


def print_ranking(pairings: list, aggregates: dict) -> None:
    """Ranking of the one-difference pairings and their sum next to the gap of the full levels."""
    ranked = [pairing for pairing in pairings if pairing['group'].startswith('one-') and pairing['name'] in aggregates]
    if not ranked:
        return
    ranked.sort(key=lambda pairing: -aggregates[pairing['name']]['goal_diff_mean'])
    width = max(len(pairing['name']) for pairing in ranked)
    print('\nOne difference against high, ranked by goal difference per game (high minus handicapped, positive = the handicap costs goals):')
    for rank, pairing in enumerate(ranked, start=1):
        agg = aggregates[pairing['name']]
        marker = '' if _separable(agg) else '   ~ not separable from 0'
        print(f'  {rank:>2}. {pairing["name"]:<{width}}  {_goal_diff_text(agg):>13}  n {agg["games"]:>3}  ({pairing["b_label"]}){marker}')
    for value_level in ('low', 'medium'):
        parts = [aggregates[pairing['name']] for pairing in ranked if pairing['group'] == f'one-{value_level}']
        expected = sum(pairing['group'] == f'one-{value_level}' for pairing in pairings)
        if not parts:
            continue
        total = sum(agg['goal_diff_mean'] for agg in parts)
        # the pairings are treated as independent, although they share their seeds
        stderr = math.sqrt(sum(agg['goal_diff_stderr'] ** 2 for agg in parts)) if all(agg['goal_diff_stderr'] is not None for agg in parts) else None
        full = aggregates.get(f'ladder:high-{value_level}')
        full_text = f'{_goal_diff_text(full)} (n {full["games"]})' if full is not None else 'not run'
        print(f'  sum of the single {value_level}-value effects ({len(parts)} of {expected} pairings): {total:+.2f} +-{_fmt(stderr, ".2f")}'
              f'   |   full high-vs-{value_level} gap (ladder:high-{value_level}): {full_text}')


def load_merge(path: str, pairings: list, ticks: int, games: dict) -> None:
    """Add the games of an earlier --json file to `games` (pairing name -> {(seed, a_team): game})."""
    with open(path, encoding='utf-8') as file:
        data = json.load(file)
    if data['meta']['ticks'] != ticks:
        print(f'warning: {path} skipped, it was played with --ticks {data["meta"]["ticks"]}', file=sys.stderr)
        return
    by_name = {pairing['name']: pairing for pairing in pairings}
    for name, stored in data['pairings'].items():
        pairing = by_name.get(name)
        if pairing is None:
            continue # not selected, or no longer part of the matrix
        if stored['a'] != pairing['a'] or stored['b'] != pairing['b']:
            print(f'warning: {name} of {path} skipped, its levels differ from the current ones', file=sys.stderr)
            continue
        for game in stored['games']:
            games[name].setdefault((game['seed'], game['a_team']), game)


def main_cli():
    """Parse the arguments, play the missing games of the selected pairings, print the tables and write --json."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--seeds', default='1-10', help="e.g. 1-10 or 1,2,7-9; 'none' plays nothing (with --merge)")
    parser.add_argument('--ticks', type=int, default=6000)
    parser.add_argument('--jobs', type=int, default=max(1, min(8, (os.cpu_count() or 2) - 1)), help='parallel processes')
    parser.add_argument('--only', default='', help='comma separated substrings, only the pairings whose name contains one of them')
    parser.add_argument('--json', default=None, metavar='OUT', help='write the games and aggregates of all pairings to this JSON file')
    parser.add_argument('--merge', nargs='*', default=[], metavar='FILE',
                        help='earlier --json files: their games are added and not played again (same --ticks and levels only)')
    parser.add_argument('--config', default='{}', help='override of Config.COMPUTER_PLAYER_KWARGS for the shared orchestrator (JSON or file)')
    parser.add_argument('--list', action='store_true', help='print the selected pairings and exit')
    args = parser.parse_args()

    override = bench.load_override(args.config)
    config = bench.deep_merge(Config.COMPUTER_PLAYER_KWARGS, override)
    skill_kwargs = config['skill_kwargs']
    filters = [text.strip() for text in args.only.split(',') if text.strip()]
    pairings = [pairing for pairing in build_pairings(skill_kwargs) if not filters or any(text in pairing['name'] for text in filters)]
    if not pairings:
        parser.error(f'--only {args.only!r} matches no pairing')
    if args.list:
        for pairing in pairings:
            print(f'{pairing["name"]:<36} A = {json.dumps(pairing["a"])}   B = {json.dumps(pairing["b"])}')
        return
    seeds = [] if args.seeds.strip().lower() == 'none' else bench.parse_seeds(args.seeds)

    games = {pairing['name']: {} for pairing in pairings} # pairing name -> {(seed, a_team): game}
    for path in args.merge:
        load_merge(path, pairings, args.ticks, games)
    merged = sum(len(of_pairing) for of_pairing in games.values())
    jobs = [
        (pairing['name'], seed, args.ticks, config, a_team, {'A': pairing['a'], 'B': pairing['b']})
        for pairing in pairings for seed in seeds for a_team in (0, 1)
        if (seed, a_team) not in games[pairing['name']]
    ]
    if not jobs and not merged:
        parser.error('nothing to play and nothing merged')
    print(f'{len(pairings)} pairings, {len(jobs)} games to play ({merged} merged), {args.ticks} ticks, {args.jobs} processes', flush=True)

    remaining = Counter(job[0] for job in jobs)
    n_pairings_to_play = len(remaining)
    finished = 0
    seconds, make_move_ms, make_move_calls = [], 0.0, 0
    start = time.perf_counter()
    pool = Pool(args.jobs) if args.jobs > 1 and len(jobs) > 1 else None
    try:
        results = pool.imap_unordered(_play_job, jobs) if pool is not None else map(_play_job, jobs)
        for name, game in results:
            seconds.append(game.pop('seconds'))
            make_move_ms += game.pop('make_move_ms_sum')
            make_move_calls += game.pop('make_move_calls')
            games[name][(game['seed'], game['a_team'])] = game
            remaining[name] -= 1
            if remaining[name] == 0:
                finished += 1
                agg = aggregate(list(games[name].values()))
                print(f'[{finished:>2}/{n_pairings_to_play}] {name:<36} n {agg["games"]:>3}  GD {_goal_diff_text(agg)}  ({time.perf_counter() - start:.0f} s)', flush=True)
    finally:
        if pool is not None:
            pool.terminate()
            pool.join()
    wall = time.perf_counter() - start

    aggregates = {name: aggregate(list(of_pairing.values())) for name, of_pairing in games.items() if of_pairing}
    print()
    print_table(pairings, aggregates)
    print_ranking(pairings, aggregates)
    if seconds:
        print(f'\nplayed {len(seconds)} games in {wall:.0f} s with {args.jobs} processes; {sum(seconds) / len(seconds):.2f} s per game within a process'
              f' (max {max(seconds):.2f}), make_move mean {make_move_ms / max(1, make_move_calls):.3f} ms per call for both teams')

    if args.json:
        output = {
            'meta': {
                'ticks': args.ticks,
                'seeds': args.seeds,
                'merged': list(args.merge),
                'config_override': override,
                'skill_kwargs': skill_kwargs,
                'created': time.strftime('%Y-%m-%d %H:%M:%S'),
            },
            'pairings': {
                pairing['name']: dict(
                    pairing,
                    games=sorted(games[pairing['name']].values(), key=lambda game: (game['seed'], game['a_team'])),
                    aggregate=aggregates[pairing['name']],
                )
                for pairing in pairings if pairing['name'] in aggregates
            },
        }
        with open(args.json, 'w', encoding='utf-8') as file:
            json.dump(output, file, indent=1)
        print(f'wrote {args.json}')


if __name__ == '__main__':
    main_cli()
