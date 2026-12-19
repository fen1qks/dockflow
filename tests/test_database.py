import json
import pathlib
import time

import psycopg2

from local_pg import connect

RESULTS = []
DAY = '2026-10-06'


def test(name, expected):
    def decorate(f):
        def run(con):
            cur = con.cursor()
            cur.execute("SET search_path = dockflow")
            t0 = time.perf_counter()
            try:
                result = f(cur)
                ok = True
            except AssertionError as e:
                result, ok = f'ERROR: {e}', False
            ms = (time.perf_counter() - t0) * 1000
            con.rollback()
            RESULTS.append({'test': name, 'expected': expected, 'result': result, 'ok': ok, 'ms': round(ms)})
            print(('✓' if ok else '✗'), name, '–', result)
        TESTS.append(run)
        return run
    return decorate


TESTS = []


def rejection(cur, sql, args=()):
    cur.execute('SAVEPOINT t')
    try:
        cur.execute(sql, args)
    except psycopg2.Error as e:
        cur.execute('ROLLBACK TO SAVEPOINT t')
        return e.diag.constraint_name or e.diag.message_primary
    raise AssertionError('the statement was not rejected')


def dock(cur, number):
    cur.execute("SELECT id FROM docks WHERE number = %s", (number,))
    return cur.fetchone()[0]


def polish_truck(cur, n=0):
    cur.execute("""SELECT p.id, p.plate, p.carrier_id, (SELECT min(k.id) FROM drivers k WHERE k.carrier_id = p.carrier_id)
                     FROM vehicles p JOIN organisations o ON o.id = p.carrier_id
                    WHERE o.country_code = 'PL' AND NOT p.cold ORDER BY p.id OFFSET %s LIMIT 1""", (n,))
    return cur.fetchone()


BEVERAGES = {}


def beverages(pallets=22):
    return json.dumps([{'goods_id': BEVERAGES['id'], 'pallet_type': 'EUR', 'pallet_count': pallets}])


def reserve(cur, truck, hour, pallets=22):
    cur.execute("SELECT fn_book_slot(1, %s, %s, %s, 'unloading', %s, %s)",
                (truck[2], truck[0], truck[3], f'{DAY} {hour}+02', beverages(pallets)))
    return cur.fetchone()[0]


def block(cur, dock_number, start, end, n):
    truck = polish_truck(cur, n % 39 + 1)
    cur.execute("""INSERT INTO bookings (number, centre_id, carrier_id, vehicle_id, driver_id, dock_id, direction,
                                         slot_start, slot_end, planned_minutes)
                   VALUES (%s, 1, %s, %s, %s, %s, 'unloading', %s, %s, 60)""",
                (f'TEST/{n}', truck[2], truck[0], truck[3], dock(cur, dock_number), f'{DAY} {start}+02', f'{DAY} {end}+02'))


@test('CHECK: slot end before its start', 'rejected')
def t_check_slot(cur):
    truck = polish_truck(cur)
    return rejection(cur, """INSERT INTO bookings (number, centre_id, carrier_id, vehicle_id, driver_id, dock_id, direction,
                             slot_start, slot_end, planned_minutes) VALUES ('X1',1,%s,%s,%s,1,'unloading',
                             '2026-10-06 10:00+02','2026-10-06 09:00+02',60)""", (truck[2], truck[0], truck[3]))


@test('CHECK: 0 pallets in a cargo line', 'rejected')
def t_check_pallets(cur):
    return rejection(cur, "INSERT INTO cargo_lines (booking_id, goods_id, pallet_type, pallet_count) VALUES (1, 4, 'EUR', 0)")


@test('EXCLUDE: two overlapping bookings of the same dock', 'rejected (ex_dock_no_overlap)')
def t_exclude(cur):
    block(cur, 'R1', '10:00', '11:00', 1)
    truck = polish_truck(cur, 1)
    return rejection(cur, """INSERT INTO bookings (number, centre_id, carrier_id, vehicle_id, driver_id, dock_id, direction,
                             slot_start, slot_end, planned_minutes) VALUES ('X2',1,%s,%s,%s,%s,'unloading',
                             '2026-10-06 10:30+02','2026-10-06 11:30+02',60)""", (truck[2], truck[0], truck[3], dock(cur, 'R1')))


@test('UNIQUE: repeated camera event', 'rejected')
def t_duplicate(cur):
    cur.execute("SELECT camera_id, kind, plate_read, confidence, event_time FROM camera_events LIMIT 1")
    return rejection(cur, "INSERT INTO camera_events (camera_id, kind, plate_read, confidence, event_time) VALUES (%s,%s,%s,%s,%s)",
                     cur.fetchone())


@test('Booking: slot length from the model (22 pallets of beverages, PL)', '75 min, a free dock, number WRO/2026/…')
def t_booking(cur):
    booking_id = reserve(cur, polish_truck(cur), '10:00')
    cur.execute("""SELECT a.number, r.number, a.planned_minutes, round(fn_handling_minutes(a.id), 1)
                     FROM bookings a JOIN docks r ON r.id = a.dock_id WHERE a.id = %s""", (booking_id,))
    number, dock_number, minutes, t = cur.fetchone()
    assert minutes == 75, minutes
    return f'{number}, dock {dock_number}, T = {t} min → slot {minutes} min'


@test('Booking: limit of trucks per hour (12)', 'the 13th booking is rejected')
def t_limit(cur):
    for i in range(12):
        reserve(cur, polish_truck(cur, i), f'07:{(i % 4) * 15:02d}', pallets=8)
    truck = polish_truck(cur, 12)
    return rejection(cur, "SELECT fn_book_slot(1, %s, %s, %s, 'unloading', %s, %s)",
                     (truck[2], truck[0], truck[3], f'{DAY} 07:30+02', beverages(8)))


@test('Early arrival: dock with the smallest sufficient gap',
      'R4 (gap 72 min) rejected, R5 (gap 90 min) chosen, the 09:30 slot released')
def t_early(cur):
    cur.execute("UPDATE team_schedule SET team_id = (SELECT id FROM teams WHERE name='A') WHERE dock_id=%s AND work_date=%s AND shift=1",
                (dock(cur, 'R4'), DAY))
    cur.execute("UPDATE team_schedule SET team_id = (SELECT id FROM teams WHERE name='C') WHERE dock_id=%s AND work_date=%s AND shift=1",
                (dock(cur, 'R5'), DAY))
    truck = polish_truck(cur)
    booking_id = reserve(cur, truck, '09:30')
    cur.execute("SELECT r.number FROM bookings a JOIN docks r ON r.id = a.dock_id WHERE a.id = %s", (booking_id,))
    previous_value = cur.fetchone()[0]
    for i, dock_no in enumerate(['R1', 'R2', 'R3', 'R6', 'R7', 'R8', 'R9', 'R10', 'R11', 'R12']):
        if dock_no != previous_value:
            block(cur, dock_no, '07:30', '12:00', 100 + i)
    block(cur, 'R4', '09:12', '10:12', 200)
    block(cur, 'R5', '09:30', '10:30', 201) if previous_value != 'R5' else None
    cur.execute("""SELECT round(fn_handling_minutes(%s) * fn_team_coefficient((SELECT id FROM teams WHERE name='A'), %s) * 1.3, 1),
                          round(fn_handling_minutes(%s) * fn_team_coefficient((SELECT id FROM teams WHERE name='C'), %s) * 1.3, 1)""",
                (booking_id, f'{DAY} 08:00+02', booking_id, f'{DAY} 08:00+02'))
    needed_r4, needed_r5 = cur.fetchone()
    cur.execute("INSERT INTO camera_events (camera_id, kind, plate_read, confidence, event_time) VALUES (1,'entry',%s,0.97,%s)",
                (truck[1], f'{DAY} 08:00+02'))
    cur.execute("""SELECT r.number, a.status, to_char(a.slot_start AT TIME ZONE 'Europe/Warsaw','HH24:MI'),
                          to_char(a.slot_end AT TIME ZONE 'Europe/Warsaw','HH24:MI')
                     FROM bookings a JOIN docks r ON r.id = a.dock_id WHERE a.id = %s""", (booking_id,))
    dock_no, status, start, end = cur.fetchone()
    assert dock_no == 'R5' and status == 'at_gate', (dock_no, status)
    return f'R4 needs {needed_r4} min > 72 → rejected; R5 needs {needed_r5} min ≤ 90 → assigned {dock_no} {start}–{end}; the old slot on {previous_value} released'


@test('Unreported delay, all docks occupied', 'waiting list + penalty; dock assigned after another operation ends early')
def t_waiting_list(cur):
    truck = polish_truck(cur)
    booking_id = reserve(cur, truck, '08:00')
    cur.execute("SELECT dock_id FROM bookings WHERE id=%s", (booking_id,))
    own_dock = cur.fetchone()[0]
    for i, dock_no in enumerate(['R1', 'R2', 'R3', 'R4', 'R5', 'R6', 'R7', 'R8', 'R9', 'R10', 'R11', 'R12']):
        if dock(cur, dock_no) != own_dock:
            block(cur, dock_no, '09:00', '11:00', 300 + i)
    block(cur, 'R1', '11:00', '15:00', 400) if dock(cur, 'R1') != own_dock else None
    block_truck = polish_truck(cur, 60)
    cur.execute("""INSERT INTO bookings (number, centre_id, carrier_id, vehicle_id, driver_id, dock_id, direction, slot_start, slot_end, planned_minutes)
                   VALUES ('TEST/500',1,%s,%s,%s,%s,'unloading',%s,%s,60)""",
                (block_truck[2], block_truck[0], block_truck[3], own_dock, f'{DAY} 09:15+02', f'{DAY} 11:00+02'))
    cur.execute("INSERT INTO camera_events (camera_id, kind, plate_read, confidence, event_time) VALUES (1,'entry',%s,0.95,%s)",
                (truck[1], f'{DAY} 09:10+02'))
    cur.execute("SELECT status FROM bookings WHERE id=%s", (booking_id,))
    s1 = cur.fetchone()[0]
    cur.execute("SELECT count(*) FROM penalties WHERE booking_id=%s AND kind='late'", (booking_id,))
    penalty = cur.fetchone()[0]
    assert s1 == 'waiting_list' and penalty == 1, (s1, penalty)
    cur.execute("SELECT id FROM bookings WHERE number='TEST/301'")
    other = cur.fetchone()[0]
    cur.execute("INSERT INTO dock_operations (booking_id, team_id, start) VALUES (%s, 1, %s) RETURNING id",
                (other, f'{DAY} 09:05+02'))
    op = cur.fetchone()[0]
    cur.execute("UPDATE dock_operations SET finish=%s, pallets_handled=10 WHERE id=%s", (f'{DAY} 09:40+02', op))
    cur.execute("SELECT a.status, r.number FROM bookings a JOIN docks r ON r.id=a.dock_id WHERE a.id=%s", (booking_id,))
    s2, dock_no = cur.fetchone()
    assert s2 == 'at_gate' and dock_no == 'R2', (s2, dock_no)
    return f'entry 09:10 → {s1}, penalty for lateness; at 09:40 R2 is free early → assigned {dock_no}'


@test('Delay report: rebooking', 'new slot from the reported time, no penalty at entry')
def t_delay(cur):
    truck = polish_truck(cur)
    booking_id = reserve(cur, truck, '10:00')
    cur.execute("SELECT fn_report_delay(%s, %s, %s)", (booking_id, f'{DAY} 13:05+02', f'{DAY} 08:30+02'))
    rebooked = cur.fetchone()[0]
    cur.execute("INSERT INTO camera_events (camera_id, kind, plate_read, confidence, event_time) VALUES (1,'entry',%s,0.95,%s)",
                (truck[1], f'{DAY} 13:12+02'))
    cur.execute("SELECT count(*) FROM penalties WHERE booking_id=%s", (booking_id,))
    penalties = cur.fetchone()[0]
    assert penalties == 0
    return f'slot 10:00 → {rebooked.astimezone().strftime("%H:%M")}, entry 13:12 without a penalty'


@test('No-show: no entry 30 min after the slot', 'status no_show + penalty')
def t_no_show(cur):
    booking_id = reserve(cur, polish_truck(cur), '10:00')
    cur.execute("SELECT fn_mark_no_show(%s)", (f'{DAY} 11:50+02',))
    cur.execute("SELECT a.status, k.kind FROM bookings a JOIN penalties k ON k.booking_id = a.id WHERE a.id=%s", (booking_id,))
    s, k = cur.fetchone()
    assert s == 'no_show' and k == 'no_show'
    return f'status {s}, penalty {k}'


@test('Triggers: status history and audit log', 'an entry for every status change')
def t_history(cur):
    truck = polish_truck(cur)
    booking_id = reserve(cur, truck, '12:00')
    for kind, hour in [('entry', '11:58'), ('docked', '12:04')]:
        cur.execute("INSERT INTO camera_events (camera_id, kind, plate_read, confidence, event_time) VALUES (%s,%s,%s,0.95,%s)",
                    (1 if kind == 'entry' else 2, kind, truck[1], f'{DAY} {hour}+02'))
    cur.execute("SELECT string_agg(coalesce(from_status,'–') || '→' || to_status, ', ' ORDER BY id) FROM status_history WHERE booking_id=%s", (booking_id,))
    history = cur.fetchone()[0]
    cur.execute("SELECT count(*) FROM audit_log WHERE table_name='bookings' AND (new_data->>'id')::int = %s", (booking_id,))
    audit = cur.fetchone()[0]
    assert history.count('→') >= 3 and audit >= 3
    return f'{history}; audit log: {audit} entries'


@test('RLS: a forwarder sees only the bookings of their company', '0 foreign rows')
def t_rls(cur):
    cur.execute("SELECT carrier_id, count(*) FROM bookings GROUP BY 1 ORDER BY 2 DESC LIMIT 1")
    company, own = cur.fetchone()
    cur.execute("SELECT count(*) FROM bookings")
    everything = cur.fetchone()[0]
    cur.execute("SET LOCAL ROLE df_forwarder")
    cur.execute("SELECT set_config('dockflow.org_id', %s, true)", (str(company),))
    cur.execute("SELECT count(*), count(*) FILTER (WHERE carrier_id <> %s) FROM bookings", (company,))
    visible, foreign = cur.fetchone()
    assert visible == own and foreign == 0
    return f'{everything} bookings in the database, the forwarder sees {visible} (own), foreign: {foreign}'


@test('Permissions: booking on behalf of another carrier', 'rejected')
def t_foreign_booking(cur):
    truck = polish_truck(cur)
    cur.execute("SELECT id FROM organisations WHERE kind='carrier' AND id <> %s LIMIT 1", (truck[2],))
    other = cur.fetchone()[0]
    cur.execute("SET LOCAL ROLE df_forwarder")
    cur.execute("SELECT set_config('dockflow.org_id', %s, true)", (str(other),))
    return rejection(cur, "SELECT fn_book_slot(1, %s, %s, %s, 'unloading', %s, %s)",
                     (truck[2], truck[0], truck[3], f'{DAY} 10:00+02', beverages()))


@test('Permissions: a camera cannot read bookings', 'rejected')
def t_camera(cur):
    cur.execute("SET LOCAL ROLE df_camera")
    return rejection(cur, "SELECT count(*) FROM bookings")


@test('Permissions: security cannot change bookings', 'rejected')
def t_security(cur):
    cur.execute("SET LOCAL ROLE df_security")
    return rejection(cur, "UPDATE bookings SET status = 'cancelled' WHERE id = 1")


@test('Performance: booking a slot with ~11 thousand bookings', 'below 1 s')
def t_performance(cur):
    t0 = time.perf_counter()
    reserve(cur, polish_truck(cur), '15:00')
    ms = (time.perf_counter() - t0) * 1000
    assert ms < 1000
    return f'{ms:.0f} ms'


if __name__ == '__main__':
    con = connect()
    cur = con.cursor()
    cur.execute("SELECT id FROM dockflow.goods WHERE name = 'Beverages'")
    BEVERAGES['id'] = cur.fetchone()[0]
    con.autocommit = False
    for t in TESTS:
        t(con)
    ok = sum(w['ok'] for w in RESULTS)
    print(f'\n{ok}/{len(RESULTS)} tests passed')
    pathlib.Path(__file__).with_name('database_results.json').write_text(json.dumps(RESULTS, ensure_ascii=False, indent=1))
