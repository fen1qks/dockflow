import datetime as dt
import json
import random

import psycopg2

from generate_history import TEAMS, DEMAND_HOURS, COUNTRIES, NO_SHOW_RATE, BREAKDOWN_RATE, GOODS, TZ, local

CENTRE_ID = 1
REPORT_RATE = 0.7
MINUTE = dt.timedelta(minutes=1)

STATE_SQL = """
SELECT a.id, a.status, a.dock_id, r.number, a.slot_start, p.plate, o.country_code, t.name, cargo.pallet_count,
       coalesce(s.doc_factor, 1), coalesce(s.equipment_factor, 1), coalesce(s.operation_factor, 1),
       coalesce(s.breakdown, false), z.entry, z.docked, z.undocked, op.id, op.start, op.finish, b.name, b.id
  FROM bookings a
  JOIN docks r ON r.id = a.dock_id
  JOIN vehicles p ON p.id = a.vehicle_id
  JOIN organisations o ON o.id = a.carrier_id
  JOIN LATERAL (SELECT q.goods_id, sum(q.pallet_count) OVER () AS pallet_count FROM cargo_lines q
                 WHERE q.booking_id = a.id ORDER BY q.pallet_count DESC LIMIT 1) cargo ON true
  JOIN goods t ON t.id = cargo.goods_id
  LEFT JOIN simulation_plan s ON s.booking_id = a.id
  LEFT JOIN dock_operations op ON op.booking_id = a.id
  LEFT JOIN LATERAL (SELECT min(e.event_time) FILTER (WHERE e.kind = 'entry') AS entry,
                            max(e.event_time) FILTER (WHERE e.kind = 'docked') AS docked,
                            max(e.event_time) FILTER (WHERE e.kind = 'undocked') AS undocked
                       FROM camera_events e WHERE e.booking_id = a.id) z ON true
  LEFT JOIN teams b ON b.id = coalesce(op.team_id, fn_team_at_dock(a.dock_id, z.docked))
 WHERE a.status IN ('at_gate', 'in_yard', 'waiting_list', 'at_dock', 'in_progress', 'finished')
   AND a.slot_start > %s - interval '3 days'
 ORDER BY a.slot_start, a.id
"""


class Engine:
    def __init__(self, con, manual=()):
        self.con, self.cur, self.manual = con, con.cursor(), set(manual)
        self.cur.execute('SET search_path = dockflow')
        self.cur.execute('SELECT id, dock_id FROM cameras WHERE centre_id = %s', (CENTRE_ID,))
        cameras = self.cur.fetchall()
        self.gate = next(k for k, r in cameras if r is None)
        self.camera = {r: k for k, r in cameras if r}

    def event(self, camera, kind, plate, t):
        self.cur.execute("INSERT INTO camera_events (camera_id, kind, plate_read, confidence, event_time) "
                         "VALUES (%s, %s, %s, 0.95, %s) ON CONFLICT DO NOTHING", (camera, kind, plate, t))

    def minute(self, t):
        cur = self.cur
        cur.execute("SELECT set_config('dockflow.now', %s, false)", (t.isoformat(),))
        cur.execute("""SELECT s.booking_id, s.arrival FROM simulation_plan s JOIN bookings a ON a.id = s.booking_id
                        WHERE a.status = 'planned' AND s.report_at <= %s AND s.arrival > %s
                          AND NOT EXISTS (SELECT 1 FROM delay_reports z WHERE z.booking_id = a.id)""", (t, t))
        for booking, arrival in cur.fetchall():
            try:
                cur.execute('SELECT fn_report_delay(%s, %s, %s)', (booking, arrival, t))
                rebooked = cur.fetchone()[0].astimezone(TZ)
                if rebooked.date() > arrival.astimezone(TZ).date():
                    cur.execute('UPDATE simulation_plan SET arrival = %s WHERE booking_id = %s',
                                (rebooked - 10 * MINUTE, booking))
            except psycopg2.Error:
                pass
        cur.execute("""INSERT INTO simulation_plan
                       SELECT a.id, a.slot_start - interval '10 minutes', NULL, 1, 1, 1, false FROM bookings a
                        WHERE a.status = 'planned' AND a.slot_start > %s
                          AND NOT EXISTS (SELECT 1 FROM simulation_plan s WHERE s.booking_id = a.id)""", (t,))
        cur.execute("""UPDATE simulation_plan s SET arrival = a.slot_start - interval '10 minutes'
                         FROM bookings a
                        WHERE a.id = s.booking_id AND a.status = 'planned' AND s.report_at IS NULL
                          AND s.arrival < a.slot_start - interval '10 minutes'
                          AND EXISTS (SELECT 1 FROM delay_reports z WHERE z.booking_id = a.id)""")
        cur.execute("""SELECT p.plate, s.arrival FROM simulation_plan s JOIN bookings a ON a.id = s.booking_id
                         JOIN vehicles p ON p.id = a.vehicle_id
                        WHERE a.status IN ('planned', 'no_show') AND s.arrival <= %s
                          AND NOT EXISTS (SELECT 1 FROM camera_events e WHERE e.booking_id = a.id)
                        ORDER BY s.arrival""", (t,))
        for plate, _ in cur.fetchall():
            self.event(self.gate, 'entry', plate, t)

        if t.minute % 5 == 0:
            cur.execute('SELECT fn_mark_no_show(%s)', (t,))
            cur.execute('SELECT fn_process_overruns(%s, %s)', (CENTRE_ID, t))
            cur.execute('SELECT fn_process_waiting(%s, %s)', (CENTRE_ID, t))
            cur.execute('SELECT fn_rebook_waiting(%s, %s)', (CENTRE_ID, t))

        cur.execute(STATE_SQL, (t,))
        state = cur.fetchall()
        is_open = 5 * 60 + 55 <= t.astimezone(TZ).hour * 60 + t.astimezone(TZ).minute < 22 * 60
        booked = {w[2] for w in state if w[14] and not w[15]}
        for (booking, status, dock, dock_number, slot, plate, country, goods_name, pallets, doc_f, equipment_f, operation_f, breakdown,
             entry, docked_at, undocked, op, start, finish, team, team_id) in state:
            if status in ('at_gate', 'in_yard'):
                if is_open and slot <= t + 5 * MINUTE and dock not in booked and entry and t >= entry + 4 * MINUTE:
                    self.event(self.camera[dock], 'docked', plate, t)
                    booked.add(dock)
            elif status == 'at_dock' and dock_number not in self.manual and team:
                doc = COUNTRIES[country][3] * doc_f
                equipment = TEAMS[team][2 if docked_at.astimezone(TZ).hour < 14 else 3] * equipment_f
                if t >= docked_at + (doc + equipment) * MINUTE:
                    cur.execute('INSERT INTO dock_operations (booking_id, team_id, start) VALUES (%s, %s, %s) RETURNING id',
                                (booking, team_id, t))
                    op = cur.fetchone()[0]
                    reason = 'no_forklift' if equipment > 20 else 'documents' if country == 'UA' and doc_f > 1.1 else None
                    if reason:
                        since = docked_at + doc * MINUTE if equipment > 20 else docked_at
                        cur.execute('INSERT INTO downtimes (operation_id, reason_code, since, until) VALUES (%s, %s, %s, %s)',
                                    (op, reason, since, t))
            elif status == 'in_progress' and dock_number not in self.manual:
                pace = TEAMS[team][0 if docked_at.astimezone(TZ).hour < 14 else 1]
                duration = pallets * GOODS[goods_name][3] * pace * operation_f * (3.5 if breakdown else 1)
                if t >= start + duration * MINUTE:
                    cur.execute('UPDATE dock_operations SET finish = %s, pallets_handled = %s, breakdown = %s WHERE id = %s',
                                (t, pallets, breakdown, op))
            elif status == 'finished':
                if not undocked and t >= finish + 3 * MINUTE:
                    self.event(self.camera[dock], 'undocked', plate, t)
                elif undocked and t >= undocked + 6 * MINUTE:
                    self.event(self.gate, 'exit', plate, t)

    def run(self, start, end):
        t = start
        while t < end:
            t += MINUTE
            self.minute(t)
        return t


def demand(cur, day, rng, level=1.0):
    cur.execute("""SELECT p.id, p.cold, o.id, o.country_code,
                          (SELECT array_agg(k.id ORDER BY k.id) FROM drivers k WHERE k.carrier_id = o.id)
                     FROM vehicles p JOIN organisations o ON o.id = p.carrier_id ORDER BY p.id""")
    trucks = cur.fetchall()
    cur.execute('SELECT name, id FROM goods')
    goods_id = dict(cur.fetchall())
    free = {True: [a for a in trucks if a[1]], False: [a for a in trucks if not a[1]]}
    for items in free.values():
        rng.shuffle(items)
    trips = []
    for goods_name, (cold, direction, kind, _, count, (pmin, pmax)) in GOODS.items():
        for _ in range(round(count * level)):
            truck = free[cold].pop()
            country = truck[3]
            deviation = rng.gauss(-10, COUNTRIES[country][2])
            trips.append({
                'goods_name': goods_name, 'goods_id': goods_id[goods_name], 'direction': direction, 'kind': kind, 'cold': cold,
                'pallets': rng.randint(pmin, pmax), 'vehicle': truck[0], 'carrier': truck[2], 'country': country,
                'driver': rng.choice(truck[4]), 'day': day,
                'start': rng.choice(DEMAND_HOURS) * 60 + rng.choice([0, 15, 30, 45]),
                'deviation': deviation, 'no_show': rng.random() < NO_SHOW_RATE, 'reports': rng.random() < REPORT_RATE,
                'notice': rng.uniform(45, 150),
                'doc_f': rng.uniform(.7, 1.3), 'equipment_f': rng.uniform(.7, 1.3), 'operation_f': rng.uniform(.9, 1.1),
                'breakdown': rng.random() < BREAKDOWN_RATE})
    rng.shuffle(trips)
    return trips


def book(cur, trip):
    lines = json.dumps([{'goods_id': trip['goods_id'], 'pallet_type': trip['kind'], 'pallet_count': trip['pallets']}])
    cur.execute("SELECT slot_start FROM fn_free_slots(%s, %s, %s, %s, %s, '2026-01-01') "
                "WHERE dock IS NOT NULL AND booked < hour_limit",
                (CENTRE_ID, trip['carrier'], trip['direction'], trip['day'], lines))
    wanted = local(trip['day'], trip['start'])
    slots = sorted((w[0] for w in cur.fetchall()), key=lambda o: (abs(o - wanted), o))
    if not slots:
        return None
    cur.execute('SELECT fn_book_slot(%s, %s, %s, %s, %s, %s, %s)',
                (CENTRE_ID, trip['carrier'], trip['vehicle'], trip['driver'], trip['direction'], slots[0], lines))
    booking = cur.fetchone()[0]
    arrival = None
    reported = None
    if not trip['no_show']:
        arrival = max(local(trip['day'], 5 * 60 + 30), slots[0] + trip['deviation'] * MINUTE)
        if trip['deviation'] > 30 and trip['reports']:
            reported = min(slots[0] - 15 * MINUTE, arrival - trip['notice'] * MINUTE)
    cur.execute('INSERT INTO simulation_plan VALUES (%s, %s, %s, %s, %s, %s, %s)',
                (booking, arrival, reported, trip['doc_f'], trip['equipment_f'], trip['operation_f'], trip['breakdown']))
    return booking
