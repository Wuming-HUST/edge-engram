"""Check calibrated TP1/TP2 A2 probe exports. This is not a device trace collector."""
import argparse
import csv
import re
import sys
from collections import defaultdict
from pathlib import Path

from measure_window import key, save
from ple_groups import header, records

TRIALS = ('b1', 'early', 'near', 'late', 'b3')
NUMBERS = 'slot generation seen_generation t0_ns eligible_ns data_ns signal_ns pre_ns post_ns consume_ns end_ns w_error_ns r_error_ns'.split()


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def load_plan(path):
    plan = {}
    for group in records(path, 'group_counts'):
        idx = key(group)
        require(all(x.strip() for x in idx) and '~' not in idx[-1] and idx not in plan,
                f'invalid or duplicate unsplit group {idx}')
        require(re.fullmatch('[0-9a-f]{64}', group['group_digest']) and
                group['phase'] in ('first', 'next', 'decode'), f'invalid group {idx}')
        plan[idx] = group
    require(len({k[0] for k in plan}) == 1, 'need one nonempty trace')
    return plan


def load_samples(path, plan, repeats, ranks):
    samples, identities, tickets, runs = {}, {}, set(), {}
    for row in records(path, 'probe'):
        idx, rank, trial = key(row), row['rank'], row['trial']
        rep = int(row['repeat'])
        tag = (idx, rank, rep, trial)
        require(idx in plan and plan[idx]['group_digest'] == row['group_digest']
                and rank in ranks and trial in TRIALS and 1 <= rep <= repeats
                and tag not in samples, f'unexpected/duplicate sample or digest {tag}')
        require(row['status'] == 'ok' and all(x.strip() for x in row.values()),
                f'missing or unsuccessful probe {tag}')
        expected = 'full_decode' if plan[idx]['phase'] == 'decode' else 'prefill_stream'
        require(row['path'] == expected, f'wrong execution path {tag}')
        identity = (row['graph_id'], row['consumer_id'])
        require(identities.setdefault((idx, rank), identity) == identity, f'graph/consumer changed {tag}')
        for name in NUMBERS:
            row[name] = int(row[name])
            require(row[name] >= 0, f'negative {name} {tag}')
        require(row['generation'] > 0 and row['generation'] == row['seen_generation'],
                f'stale slot {tag}')
        ticket = (row['run_id'], rank, row['slot'], row['generation'])
        require(ticket not in tickets, f'reused ticket {tag}')
        tickets.add(ticket)
        require(runs.setdefault(row['run_id'], (rep, trial)) == (rep, trial),
                f'run reused across trials {tag}')
        require(row['t0_ns'] <= row['eligible_ns'] and
                row['t0_ns'] <= row['pre_ns'] <= row['post_ns'] <= row['consume_ns'] <= row['end_ns']
                and row['data_ns'] <= row['signal_ns'] <= row['post_ns'],
                f'bad time order {tag}')
        samples[tag] = row
    return samples


def check(args):
    plan = load_plan(args.plan)
    ranks = tuple(map(str, range(args.tp)))
    samples = load_samples(args.probe, plan, args.repeats, ranks)
    details, anchors, failed = [], defaultdict(list), []
    for idx, group in plan.items():
        for rep in range(1, args.repeats + 1):
            for trial in TRIALS:
                pair = [samples.get((idx, rank, rep, trial)) for rank in ranks]
                require(all(pair) and len({x['run_id'] for x in pair}) == 1,
                        f'missing or mismatched TP{args.tp} observation {idx}/{rep}/{trial}')
            for rank in ranks:
                ref = samples[idx, rank, rep, 'b1']
                w = ref['pre_ns'] - ref['t0_ns']
                dw = ref['w_error_ns']
                baseline = ref['post_ns'] - ref['pre_ns']
                anchors[rep].append(dict(
                    **{k: ref[k] for k in ('trace_id', 'request_id', 'group_id', 'group_digest',
                                         'rank', 'clock_id', 't0_ns', 'eligible_ns', 'w_error_ns')},
                    reference='pre_wait', need_ns=ref['pre_ns'], ref_ready_ns=ref['signal_ns']))
                for trial in TRIALS:
                    row = samples[idx, rank, rep, trial]
                    release = row['signal_ns'] - row['t0_ns']
                    gap = release - w
                    err = dw + row['r_error_ns']
                    observed = row['post_ns'] - row['pre_ns'] - baseline
                    drift = row['pre_ns'] - row['t0_ns'] - w
                    reasons = []
                    initial = samples[idx, rank, 1, 'b1']
                    if abs(w - (initial['pre_ns'] - initial['t0_ns'])) > args.drift_ns:
                        reasons.append('repeat_drift')
                    if trial in ('b1', 'b3'):
                        if (row['signal_ns'] > row['pre_ns'] or
                                row['post_ns'] - row['pre_ns'] > args.wait_ns):
                            reasons.append('blocked_reference')
                    elif trial == 'early' and gap + err >= 0:
                        reasons.append('no_clear_early')
                    elif trial == 'near' and abs(gap) > err + args.near_ns:
                        reasons.append('missed_knee')
                    elif trial == 'late' and (gap - err <= args.wait_ns or observed <= args.wait_ns):
                        reasons.append('no_resolved_late_wait')
                    if abs(drift) > args.drift_ns:
                        reasons.append('predecessor_drift')
                    if abs(observed - max(0, gap)) > args.wait_ns + err:
                        reasons.append('wait_mismatch')
                    if reasons:
                        failed.append((idx, rank, rep, trial, reasons))
                    details.append(dict(**{k: row[k] for k in ('trace_id', 'request_id', 'group_id',
                                                              'rank', 'repeat', 'trial', 'run_id')},
                                        phase=group['phase'], candidate_w_ns=w,
                                        usable_ns=ref['pre_ns'] - ref['eligible_ns'],
                                        release_ns=release, bound_ns=err, pre_drift_ns=drift,
                                        predicted_ns=max(0, gap), observed_ns=observed,
                                        end_delta_ns=row['end_ns'] - row['t0_ns'] -
                                                     (ref['end_ns'] - ref['t0_ns']),
                                        reason=','.join(reasons) or 'consistent'))
    args.out.mkdir(parents=True, exist_ok=False)
    save(args.out, 'checks', list(details[0]), details)
    if failed:
        print(f'{len(failed)} inconsistencies, first {failed[0]}. No anchors exported.', file=sys.stderr)
        return 2
    for rep, rows in anchors.items():
        save(args.out, f'anchors_{rep}', header('anchors'), rows)
    print('Numerical checks only. Review device dependencies, clocks, B0/B3 and correctness before E5.')
    return 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan', help='predeclared unsplit probe groups')
    parser.add_argument('probe', help='calibrated data/probe.csv format')
    parser.add_argument('out', type=Path)
    parser.add_argument('--tp', type=int, choices=[1, 2], default=2)
    parser.add_argument('--repeats', type=int, default=3)
    for name in ('wait', 'drift', 'near'):
        parser.add_argument('--' + name + '-ns', required=True, type=int)
    args = parser.parse_args()
    if args.repeats < 3 or min(args.wait_ns, args.drift_ns, args.near_ns) < 0:
        parser.error('need >=3 repeats and nonnegative predeclared tolerances')
    try:
        sys.exit(check(args))
    except (OSError, ValueError, csv.Error) as exc:
        parser.error(str(exc))
