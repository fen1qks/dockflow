import datetime as dt
import json
import pathlib
import random
import statistics
import sys

import generate_history as history
from engine import Engine, demand, book

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'tests'))
from local_pg import copy_database, connect

DAYS = [dt.date(2026, 10, d) for d in range(5, 18) if dt.date(2026, 10, d).isoweekday() <= 6]


def current_state(trips, roster):
    docks = [f'R{n}' for n in range(1, 13)]
    booked = {r: [] for r in docks}
    items = []
    for k in trips:
        start = k['start']
        candidates = [r for r in docks if (int(r[1:]) >= 10) == k['cold']]
        while True:
            free = [r for r in candidates if all(not (start < b and a < start + 60) for a, b in booked[r])]
            if free or start > 21 * 60:
                break
            start += 15
        if not free:
            continue
        booked[free[0]].append((start, start + 60))
        k['slot'] = start
        if not k['no_show']:
            items.append((max(5 * 60 + 30, start + k['deviation']), k))
    free_from, results = {r: 360 for r in docks}, []
    for arrival, k in sorted(items, key=lambda x: x[0]):
        candidates = [r for r in docks if int(r[1:]) >= 10 or not k['cold']]
        r = min(candidates, key=lambda x: (free_from[x], int(x[1:]) >= 10))
        docked_at = max(arrival + 4, free_from[r] + 1)
        shift = 1 if docked_at < 14 * 60 else 2
        b = history.TEAMS[roster[(k['day'], shift, r)]]
        operation_start = docked_at + history.COUNTRIES[k['country']][3] * k['doc_f'] + b[1 + shift] * k['equipment_f']
        finish = operation_start + k['pallets'] * history.GOODS[k['goods_name']][3] * b[shift - 1] * k['operation_f'] * (3.5 if k['breakdown'] else 1)
        free_from[r] = finish + 3
        results.append((arrival, docked_at - arrival, finish + 9 - arrival, finish,
                        docked_at - max(arrival, k['slot']) if arrival <= k['slot'] + 15 else None))
    return results


def summarise(waiting, stay, arrivals, finishes, after_slot):
    pos = sorted(waiting)
    punctual = [x for x in after_slot if x is not None]
    return {'vehicles': len(stay), 'waiting': round(statistics.mean(waiting)),
            'waiting_median': round(statistics.median(waiting)), 'waiting_p90': round(pos[int(.9 * len(pos))]),
            'stay': round(statistics.mean(stay)), 'over_60': round(100 * sum(o > 60 for o in waiting) / len(pos)),
            'punctual_waiting': round(statistics.mean(max(0, x) for x in punctual)),
            'punctual_within_15': round(100 * sum(x <= 15 for x in punctual) / len(punctual)),
            'after_22': sum(k >= 22 * 60 for k in finishes),
            'peak_6_9': round(100 * sum(p < 9 * 60 for p in arrivals) / len(arrivals))}


def compare(level, forklift):
    history.TEAMS['B'] = (1.08, 1.08, 5, 5) if forklift else (1.08, 1.30, 5, 48)
    copy_database('postgres', 'dockflow_comparison')
    con = connect(database='dockflow_comparison')
    cur = con.cursor()
    if forklift:
        cur.execute("UPDATE team_coefficients SET coefficient = 1.10 WHERE team_id = (SELECT id FROM teams WHERE name = 'B')")
    cur.execute("SELECT p.work_date, p.shift, r.number, b.name FROM team_schedule p JOIN docks r ON r.id = p.dock_id JOIN teams b ON b.id = p.team_id")
    roster = {(d, z, r): b for d, z, r, b in cur.fetchall()}
    rng = random.Random(58091)
    before, slots, without_slot = [], {}, 0
    for d in DAYS:
        trips = demand(cur, d, rng, level)
        before += current_state(trips, roster)
        for k in trips:
            booking = book(cur, k)
            if booking is None:
                without_slot += 1
                continue
            cur.execute('SELECT slot_start FROM bookings WHERE id = %s', (booking,))
            slots[booking] = cur.fetchone()[0]
    engine = Engine(con)
    for d in DAYS:
        engine.run(history.local(d, 5 * 60), history.local(d, 24 * 60 + 60))
    cur.execute("""SELECT waiting_minutes, stay_minutes, extract(hour FROM entry AT TIME ZONE 'Europe/Warsaw') * 60
                          + extract(minute FROM entry AT TIME ZONE 'Europe/Warsaw'),
                          ((finish AT TIME ZONE 'Europe/Warsaw')::date - (entry AT TIME ZONE 'Europe/Warsaw')::date) * 1440
                          + extract(hour FROM finish AT TIME ZONE 'Europe/Warsaw') * 60, booking_id, entry, docked
                     FROM v_visits WHERE entry >= '2026-10-05' AND exit IS NOT NULL""")
    after = []
    for w in cur.fetchall():
        slot = slots[w[4]]
        delay = (w[6] - max(w[5], slot)).total_seconds() / 60 if w[5] <= slot + dt.timedelta(minutes=15) else None
        after.append([float(x) for x in w[:4]] + [delay])
    cur.execute("SELECT status, count(*) FROM bookings WHERE slot_start >= '2026-10-05' GROUP BY 1 ORDER BY 2 DESC")
    statuses = dict(cur.fetchall())
    cur.execute('SELECT count(*) FROM delay_reports')
    delay_count = cur.fetchone()[0]
    con.close()
    return {'level': level, 'extra_forklift': forklift,
            'trucks_per_day': round(sum(t[4] for t in history.GOODS.values()) * level),
            'without_slot': without_slot, 'statuses': statuses, 'reported_delays': delay_count,
            'current_state': summarise([w[1] for w in before], [w[2] for w in before], [w[0] for w in before],
                                       [w[3] for w in before], [w[4] for w in before]),
            'dockflow': summarise(*[[w[i] for w in after] for i in range(5)])}


def main():
    results = []
    for level in (0.8, 0.9):
        for forklift in (False, True):
            results.append(compare(level, forklift))
            print(json.dumps(results[-1], ensure_ascii=False), flush=True)
    path = pathlib.Path(__file__).resolve().parent.parent / 'tests' / 'comparison_results.json'
    path.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
