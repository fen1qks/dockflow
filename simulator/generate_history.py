import datetime as dt
import random
import sys
import uuid
import zoneinfo
import pathlib

from psycopg2.extras import execute_values

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'tests'))
from local_pg import connect

random.seed(2026)
TZ = zoneinfo.ZoneInfo('Europe/Warsaw')
START_DATE, END_DATE = dt.date(2026, 7, 1), dt.date(2026, 9, 30)
SCHEDULE_END = dt.date(2026, 10, 31)

COUNTRIES = {
    'PL': ('Poland', 55, 20, 6), 'DE': ('Germany', 12, 35, 8), 'UA': ('Ukraine', 10, 150, 22),
    'CZ': ('Czechia', 8, 30, 8), 'LT': ('Lithuania', 6, 70, 9), 'RO': ('Romania', 5, 90, 10),
    'NL': ('Netherlands', 4, 45, 8),
}
GOODS = {
    'Beverages': (False, 'unloading', 'EUR', 2.7, 35, (10, 33)),
    'Household chemicals': (False, 'unloading', 'EUR', 2.9, 25, (10, 33)),
    'Frozen food': (True, 'unloading', 'EUR', 3.6, 18, (12, 33)),
    'Returns': (False, 'unloading', 'MIX', 5.5, 12, (3, 15)),
    'Mixed groupage': (False, 'loading', 'MIX', 4.8, 50, (8, 24)),
}
TEAMS = {
    'A': (0.92, 0.92, 0, 0), 'B': (1.08, 1.30, 5, 48), 'C': (0.97, 0.97, 0, 0),
    'D': (1.03, 1.03, 0, 0), 'E': (1.00, 1.00, 0, 0), 'F': (0.98, 0.98, 0, 0),
}
NO_SHOW_RATE = 0.03
BREAKDOWN_RATE = 0.02
DEMAND_HOURS = [6] * 18 + [7] * 16 + [8] * 12 + [9] * 9 + [10] * 9 + [11] * 8 + [12] * 7 \
    + [13] * 6 + [14] * 6 + [15] * 5 + [16] * 4 + [17] * 3 + [18] * 3 + [19] * 2 + [20] * 2


def make_plate(country):
    L, C = 'ABCDEFGHJKLMNPRSTUVWXYZ', '0123456789'
    r = lambda s, n: ''.join(random.choice(s) for _ in range(n))
    return {'PL': f'D{random.choice("WLKBJ")} {r(C, 1)}{r(L, 2)}{r(C, 2)}', 'DE': f'{r(L, 1)}-{r(L, 2)} {r(C, 4)}',
            'UA': f'{r(L, 2)}{r(C, 4)}{r(L, 2)}', 'CZ': f'{r(C, 1)}{r(L, 1)}{r(C, 1)} {r(C, 4)}',
            'LT': f'{r(L, 3)} {r(C, 3)}', 'RO': f'B {r(C, 2)} {r(L, 3)}', 'NL': f'{r(L, 2)}-{r(C, 3)}-{r(L, 1)}'}[country]


def local(d, minutes):
    return dt.datetime.combine(d, dt.time()).replace(tzinfo=TZ) + dt.timedelta(minutes=minutes)


def main():
    con = connect(new_database=True)
    cur = con.cursor()
    cur.execute("SET session_replication_role = replica")

    execute_values(cur, "INSERT INTO countries VALUES %s",
                   [(k, v[0], 10) for k, v in COUNTRIES.items()])
    execute_values(cur, "INSERT INTO pallet_types VALUES %s",
                   [('EUR', 'EUR pallet 120×80'), ('IND', 'Industrial pallet 120×100'), ('MIX', 'Mixed pallet')])
    execute_values(cur, "INSERT INTO downtime_reasons VALUES %s",
                   [('no_forklift', 'No free forklift'), ('documents', 'Waiting for documents'),
                    ('forklift_breakdown', 'Forklift breakdown'), ('no_space', 'No space in the buffer zone')])
    goods_id = {}
    for i, (n, t) in enumerate(GOODS.items(), 1):
        cur.execute("INSERT INTO goods (name, cold, default_min_per_pallet) VALUES (%s,%s,3.0) RETURNING id",
                    (n, t[0]))
        goods_id[n] = cur.fetchone()[0]

    cur.execute("INSERT INTO organisations (name, tax_id, country_code, kind) VALUES ('WroLog Sp. z o.o.','8992990001','PL','operator') RETURNING id")
    operator = cur.fetchone()[0]
    cur.execute("""INSERT INTO centres (organisation_id, name, address, opens_at, closes_at)
                   VALUES (%s,'CD Bielany Wrocławskie','ul. Logistyczna 1, 55-040 Bielany Wrocławskie','06:00','22:00')
                   RETURNING id""", (operator,))
    centre = cur.fetchone()[0]
    docks = {}
    for n in range(1, 13):
        cur.execute("INSERT INTO docks (centre_id, number, cold) VALUES (%s,%s,%s) RETURNING id",
                    (centre, f'R{n}', n >= 10))
        docks[f'R{n}'] = cur.fetchone()[0]
    execute_values(cur, "INSERT INTO hourly_limits VALUES %s",
                   [(centre, d, h, 12 if h < 14 else 10) for d in range(1, 7) for h in range(6, 22)])
    cur.execute("INSERT INTO cameras (centre_id, kind, api_key_hash) VALUES (%s,'gate',%s) RETURNING id",
                (centre, uuid.uuid4().hex))
    gate_camera = cur.fetchone()[0]
    dock_cameras = {}
    for dock_no, dock_id in docks.items():
        cur.execute("INSERT INTO cameras (centre_id, dock_id, kind, api_key_hash) VALUES (%s,%s,'dock',%s) RETURNING id",
                    (centre, dock_id, uuid.uuid4().hex))
        dock_cameras[dock_id] = cur.fetchone()[0]
    teams = {}
    first_names = ['Adam', 'Piotr', 'Marek', 'Tomasz', 'Paweł', 'Michał', 'Jan', 'Krzysztof', 'Andrzej']
    last_names = ['Nowak', 'Kowalski', 'Wiśniewski', 'Wójcik', 'Kamiński', 'Lewandowski', 'Zieliński', 'Szymański']
    for b in TEAMS:
        cur.execute("INSERT INTO teams (centre_id, name) VALUES (%s,%s) RETURNING id", (centre, b))
        teams[b] = cur.fetchone()[0]
        for _ in range(3):
            cur.execute("INSERT INTO workers (centre_id, first_name, last_name) VALUES (%s,%s,%s) RETURNING id",
                        (centre, random.choice(first_names), random.choice(last_names)))
            cur.execute("INSERT INTO team_members VALUES (%s,%s,'2026-01-01',NULL)", (teams[b], cur.fetchone()[0]))
    execute_values(cur, "INSERT INTO users (organisation_id, keycloak_id, email, role) VALUES %s",
                   [(operator, str(uuid.uuid4()), f'{r}@wrolog.example', r)
                    for r in ['admin', 'manager', 'dispatcher', 'security', 'team_leader']])

    groups = [['R1', 'R2', 'R3', 'R4'], ['R5', 'R6', 'R7', 'R8'], ['R9', 'R10', 'R11', 'R12']]
    roster, schedule = {}, []
    d = START_DATE
    while d <= SCHEDULE_END:
        if d.isoweekday() <= 6:
            morning, afternoon = (['A', 'B', 'C'], ['D', 'E', 'F']) if d.isocalendar().week % 2 == 0 else (['D', 'E', 'F'], ['A', 'B', 'C'])
            for shift, crew in ((1, morning), (2, afternoon)):
                for i, b in enumerate(crew):
                    for dock_no in groups[(i + d.toordinal()) % 3]:
                        roster[(d, shift, dock_no)] = b
                        schedule.append((docks[dock_no], d, shift, teams[b]))
        d += dt.timedelta(days=1)
    execute_values(cur, "INSERT INTO team_schedule VALUES %s", schedule)

    weighted_countries = [k for k, v in COUNTRIES.items() for _ in range(v[1])]
    carriers, used_plates = [], set()
    for i in range(65):
        country = weighted_countries[i * len(weighted_countries) // 65]
        cur.execute("INSERT INTO organisations (name, tax_id, country_code, kind) VALUES (%s,%s,%s,'carrier') RETURNING id",
                    (f'Carrier {country}-{i + 1:02d}', f'{country}{1000000 + i}', country))
        carrier_id = cur.fetchone()[0]
        trucks = []
        for _ in range(random.randint(3, 10)):
            cold = random.random() < 0.25
            plate = make_plate(country)
            while plate in used_plates:
                plate = make_plate(country)
            used_plates.add(plate)
            cur.execute("INSERT INTO vehicles (carrier_id, plate, cold) VALUES (%s,%s,%s) RETURNING id",
                        (carrier_id, plate, cold))
            trucks.append((cur.fetchone()[0], plate, cold))
        drivers = []
        for _ in range(len(trucks)):
            cur.execute("INSERT INTO drivers (carrier_id, full_name, phone) VALUES (%s,%s,%s) RETURNING id",
                        (carrier_id, f'Driver {random.randint(100, 999)}', f'+{random.randint(10**10, 10**11 - 1)}'))
            drivers.append(cur.fetchone()[0])
        carriers.append((carrier_id, country, trucks, drivers))
    weighted_carriers = [p for p in carriers for _ in range(len(p[2]))]

    bookings, lines, events, operations, downtimes, penalties = [], [], [], [], [], []
    booking_no, operation_no = 0, 0
    d = START_DATE
    while d <= END_DATE:
        if d.isoweekday() > 6:
            d += dt.timedelta(days=1)
            continue
        booked = {dock_no: [] for dock_no in docks}
        day_trips, used_trucks = [], set()
        for goods_name, (cold, direction, kind, mpp, count, (pmin, pmax)) in GOODS.items():
            for _ in range(count):
                while True:
                    carrier = random.choice(weighted_carriers)
                    matching = [a for a in carrier[2] if a[2] == cold and a[0] not in used_trucks]
                    if matching:
                        break
                truck = random.choice(matching)
                used_trucks.add(truck[0])
                start = random.choice(DEMAND_HOURS) * 60 + random.choice([0, 15, 30, 45])
                day_trips.append([goods_name, carrier, truck, start, random.randint(pmin, pmax)])
        random.shuffle(day_trips)
        for z in day_trips:
            goods_name, start = z[0], z[3]
            cold = GOODS[goods_name][0]
            candidates = [dock_no for dock_no in docks if (int(dock_no[1:]) >= 10) == cold]
            while True:
                free = [dock_no for dock_no in candidates if all(not (start < b and a < start + 60) for a, b in booked[dock_no])]
                if free or start > 21 * 60:
                    break
                start += 15
            if not free:
                continue
            dock_no = free[0]
            booked[dock_no].append((start, start + 60))
            z[3] = start
            z.append(dock_no)
        day_trips = [z for z in day_trips if len(z) == 6]

        free_from = {dock_no: 6 * 60 for dock_no in docks}
        arrivals = []
        for goods_name, carrier, truck, start, pallets, slot_dock in day_trips:
            booking_no += 1
            booking = (booking_no, f'WRO/2026/{booking_no:05d}', centre, carrier[0], truck[0], random.choice(carrier[3]),
                  docks[slot_dock], GOODS[goods_name][1], local(d, start), local(d, start + 60), 60)
            lines.append((booking_no, goods_id[goods_name], GOODS[goods_name][2], pallets))
            if random.random() < NO_SHOW_RATE:
                bookings.append(booking + ('no_show',))
                penalties.append((booking_no, 'no_show', local(d, start + 90)))
                continue
            sd = COUNTRIES[carrier[1]][2]
            arrival = max(5 * 60 + random.uniform(0, 45), start + random.gauss(-10, sd))
            arrivals.append((arrival, booking, goods_name, carrier, truck, pallets))
        arrivals.sort(key=lambda x: x[0])
        for arrival, booking, goods_name, carrier, truck, pallets in arrivals:
            cold, direction, kind, mpp, _, _ = GOODS[goods_name]
            candidates = [dock_no for dock_no in docks if int(dock_no[1:]) >= 10 or not cold]
            dock_no = min(candidates, key=lambda r: (free_from[r], int(r[1:]) >= 10))
            docked_at = max(arrival + random.uniform(4, 8), free_from[dock_no] + random.uniform(2, 5))
            shift = 1 if docked_at < 14 * 60 else 2
            b = roster[(d, shift, dock_no)]
            pace, _, ext1, ext2 = TEAMS[b]
            pace = TEAMS[b][shift - 1]
            extra = ext1 if shift == 1 else ext2
            doc = COUNTRIES[carrier[1]][3] * random.uniform(0.7, 1.3)
            operation_start = docked_at + doc + extra * random.uniform(0.7, 1.3)
            breakdown = random.random() < BREAKDOWN_RATE
            operation_time = pallets * mpp * pace * random.uniform(0.9, 1.1) * (3.5 if breakdown else 1)
            finish = operation_start + operation_time
            undocked = finish + random.uniform(2, 5)
            left_at = undocked + random.uniform(4, 10)
            free_from[dock_no] = undocked
            operation_no += 1
            bookings.append(booking + ('exit',))
            operations.append((operation_no, booking[0], teams[b], local(d, operation_start), local(d, finish), pallets,
                             1 if random.random() < (0.05 if extra > 20 else 0.02) else 0, breakdown))
            if extra > 20:
                downtimes.append((operation_no, 'no_forklift', local(d, docked_at + doc), local(d, operation_start)))
            elif carrier[1] == 'UA' and random.random() < 0.3:
                downtimes.append((operation_no, 'documents', local(d, docked_at), local(d, docked_at + doc)))
            elif random.random() < 0.03:
                downtimes.append((operation_no, random.choice(['forklift_breakdown', 'no_space']),
                                  local(d, operation_start), local(d, operation_start + 5)))
            plate = truck[1]
            events += [(gate_camera, 'entry', plate, round(random.uniform(0.85, 0.99), 2), local(d, arrival), booking[0]),
                          (dock_cameras[docks[dock_no]], 'docked', plate, 0.95, local(d, docked_at), booking[0]),
                          (dock_cameras[docks[dock_no]], 'undocked', plate, 0.95, local(d, undocked), booking[0]),
                          (gate_camera, 'exit', plate, round(random.uniform(0.85, 0.99), 2), local(d, left_at), booking[0])]
        d += dt.timedelta(days=1)

    execute_values(cur, """INSERT INTO bookings (id, number, centre_id, carrier_id, vehicle_id, driver_id, dock_id,
                           direction, slot_start, slot_end, planned_minutes, status) VALUES %s""", bookings, page_size=2000)
    cur.execute("SELECT setval('bookings_id_seq', (SELECT max(id) FROM bookings)), setval('booking_number_seq', (SELECT max(id) FROM bookings))")
    execute_values(cur, "INSERT INTO cargo_lines (booking_id, goods_id, pallet_type, pallet_count) VALUES %s", lines, page_size=2000)
    execute_values(cur, "INSERT INTO dock_operations (id, booking_id, team_id, start, finish, pallets_handled, damages, breakdown) VALUES %s",
                   operations, page_size=2000)
    cur.execute("SELECT setval('dock_operations_id_seq', (SELECT max(id) FROM dock_operations))")
    execute_values(cur, "INSERT INTO downtimes (operation_id, reason_code, since, until) VALUES %s", downtimes, page_size=2000)
    execute_values(cur, "INSERT INTO camera_events (camera_id, kind, plate_read, confidence, event_time, booking_id) VALUES %s",
                   events, page_size=5000)
    execute_values(cur, "INSERT INTO penalties (booking_id, kind, charged_at) VALUES %s", penalties)
    cur.execute("SET session_replication_role = origin")
    cur.execute("SELECT fn_recalculate_model('2026-10-01 00:00+02', 92)")

    print(f'bookings: {len(bookings)}, operations: {len(operations)}, camera events: {len(events)}, '
          f'downtimes: {len(downtimes)}, no-show: {len(penalties)}')


if __name__ == '__main__':
    main()
