"""Session-clustered paired bootstrap for one scalar metric and scenario."""
import argparse
import json
import math
import random
from collections import defaultdict
from statistics import fmean

from ple_groups import records


def paired_interval(means, direction, draws, seed):
    sign = 1 if direction == 'latency' else -1

    def loss(sample):
        a, b = map(fmean, zip(*sample))
        return sign * (b/a - 1) * 100

    if not draws:
        return loss(means), None
    rng = random.Random(seed)
    draws = sorted(loss(rng.choices(means, k=len(means))) for _ in range(draws))
    lo, hi = (draws[math.ceil(p*len(draws))-1] for p in (.025, .975))
    return loss(means), (lo, hi)


def evaluate(args):
    sessions = defaultdict(list)
    seen = set()
    orders = {'AB': 0, 'BA': 0}
    config = None
    failed = []
    for row in records(args.pairs, 'pairs'):
        attrs = {k: row[k] for k in ('scenario','metric','direction','baseline','candidate')}
        config = config or attrs
        if attrs != config or not all(v.strip() for v in attrs.values()):
            raise ValueError('one nonempty scenario, metric and arm contrast per file')
        if row['direction'] not in ('latency', 'throughput') or row['baseline']==row['candidate']:
            raise ValueError('bad direction or same arm')
        session = row['session']
        key = (session, row['pair'])
        if not all(k.strip() for k in key) or key in seen:
            raise ValueError(f'empty or duplicate session/pair {key}')
        seen.add(key)
        if row['order'] not in orders:
            raise ValueError('order must be AB or BA')
        orders[row['order']] += 1
        if row['base_status'] != 'ok' or row['test_status'] != 'ok':
            failed.append(key)
            continue
        values = tuple(float(row[k]) for k in ('base_value','test_value'))
        if not all(math.isfinite(v) and v > 0 for v in values):
            raise ValueError(f'expected positive measurements {key}')
        sessions[session].append(values)
    if not seen:
        raise ValueError('empty pairs')
    result = dict(config, pairs=len(seen), sessions=len(sessions), orders=orders,
                  failed=failed, seed=args.seed, draws=args.draws, margin_pct=args.margin_pct)
    if failed or not min(orders.values()) or abs(orders['AB']-orders['BA']) > 1:
        print(json.dumps(dict(result, screening='incomplete_or_unbalanced_order')))
        return 2
    # Each session gets equal weight regardless of repetitions.
    means = [tuple(map(fmean, zip(*sessions[s]))) for s in sorted(sessions)]
    point, interval = paired_interval(means, config['direction'],
                                      args.draws if len(means) >= args.min_sessions else 0, args.seed)
    result.update(loss_pct=point, screening='descriptive_only')
    if interval:
        lo, hi = interval
        result.update(ci95_pct=[lo, hi], screening=(
            'within_margin' if hi <= args.margin_pct else
            'above_margin' if lo > args.margin_pct else 'uncertain'))
    print(json.dumps(result, allow_nan=False))
    return 0


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('pairs')
    p.add_argument('--margin-pct', required=True, type=float)
    p.add_argument('--min-sessions', required=True, type=int)
    p.add_argument('--draws', type=int, default=10000)
    p.add_argument('--seed', type=int, default=17)
    args = p.parse_args()
    if (args.min_sessions < 2 or args.draws < 1000 or
            not math.isfinite(args.margin_pct) or args.margin_pct < 0):
        p.error('require at least 2 sessions, 1000 draws and finite nonnegative margin')
    raise SystemExit(evaluate(args))
