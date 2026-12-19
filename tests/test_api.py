import datetime as dt
import hashlib
import json
import os
import pathlib
import sys
import time
import zoneinfo

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'backend'), str(ROOT / 'simulator')]
from local_pg import copy_database, connect

DATABASE = 'dockflow_test'
os.environ.update(DOCKFLOW_DATABASE=DATABASE, DJANGO_SETTINGS_MODULE='dockflow.settings', DOCKFLOW_DEMO='1')
copy_database('dockflow_template', DATABASE)

import django

django.setup()

import pyotp
from django.core.cache import cache
from django.db import connection
from django.test import Client

ACCOUNTS = json.loads((ROOT / 'simulator' / 'demo_accounts.json').read_text(encoding='utf-8'))
RESULTS, TESTS = [], []
OWNER = connect(database=DATABASE).cursor()


class Session:
    def __init__(self, role=None, **headers):
        self.c = Client()
        self.n = headers
        if role:
            cache.clear()
            email = next(k['email'] for k in ACCOUNTS['accounts'] if k['role'] == role)
            r = self.c.post('/api/auth/login/', {'email': email, 'password': ACCOUNTS['password']}, content_type='application/json')
            assert r.status_code == 200, r.content
            self.n = {'HTTP_AUTHORIZATION': f"Bearer {r.json()['access']}"}

    def __call__(self, method, address, data=None, **kw):
        cache.clear()
        if method == 'get':
            return self.c.get(address, data or {}, **self.n)
        return getattr(self.c, method)(address, json.dumps(data or {}), content_type='application/json', **self.n, **kw)


def sql(query, *params):
    OWNER.execute(query, params)
    return OWNER.fetchone() if OWNER.description else None


def test(code, name):
    def decorate(f):
        TESTS.append((code, name, f))
        return f
    return decorate


def local_time(text):
    return dt.datetime.fromisoformat(text).astimezone(zoneinfo.ZoneInfo('Europe/Warsaw'))


def cargo(name='Beverages', pallets=22, direction='unloading'):
    return {'direction': direction, 'cargo': [{'goods': sql('SELECT id FROM goods WHERE name = %s', name)[0],
                                               'pallet_type': 'EUR', 'pallets': pallets}]}


def book(s, day='2026-10-08', from_hour=0, **kw):
    d = cargo(**kw)
    w = s('post', '/api/slots/', {**d, 'date': day}).json()
    slot = next(o for o in w['slots'] if o['dock'] and o['booked'] < o['limit'] and local_time(o['start']).hour >= from_hour)
    truck = next(p for p in s('get', '/api/vehicles/').json())
    direction = s('get', '/api/drivers/').json()[0]
    r = s('post', '/api/bookings/', {**d, 'start': slot['start'], 'vehicle': truck['id'], 'driver': direction['id']})
    assert r.status_code == 201, r.content
    return r.json(), w, truck


@test('F01', 'Login: correct password, wrong password, lock after 10 attempts')
def t1():
    Session('manager')
    s = Session()
    email = 'security@wrolog.example'
    codes = [s('post', '/api/auth/login/', {'email': email, 'password': 'wrong-password'}).status_code for _ in range(10)]
    assert set(codes) == {401}, codes
    r = s('post', '/api/auth/login/', {'email': email, 'password': ACCOUNTS['password']})
    assert r.status_code == 423, r.status_code
    sql('UPDATE accounts SET locked_until = NULL')
    return '10 × 401, then 423 (account locked)'


@test('F01', 'Two-factor login (2FA)')
def t2():
    s = Session('admin')
    secret = s('post', '/api/auth/2fa/').json()['secret']
    assert s('put', '/api/auth/2fa/', {'code': pyotp.TOTP(secret).now()}).status_code == 200
    a = Session()
    data = {'email': 'admin@wrolog.example', 'password': ACCOUNTS['password']}
    without = a('post', '/api/auth/login/', data)
    z = a('post', '/api/auth/login/', {**data, 'code': pyotp.TOTP(secret).now()})
    sql("UPDATE accounts SET totp_enabled = false")
    assert without.status_code == 401 and without.json()['totp_required'] and z.status_code == 200
    return 'without the code 401, with the code 200'


@test('F02', 'The administrator changes the limit and the buffer, another role is refused')
def t3():
    a = Session('admin')
    r = a('patch', '/api/admin/config/', {'centre': {'buffer': 25}, 'limits': [{'hour': 7, 'trucks': 9}]}).json()
    assert r['centre']['buffer'] == 25 and next(x for x in r['limits'] if x['hour'] == 7)['trucks'] == 9
    a('patch', '/api/admin/config/', {'centre': {'buffer': 30}, 'limits': [{'hour': 7, 'trucks': 12}]})
    assert Session('dispatcher')('patch', '/api/admin/config/', {}).status_code == 403
    return 'saved 200, dispatcher 403'


@test('F03', 'Import of historical data from CSV')
def t4():
    a = Session('admin')
    with open(ROOT / 'data' / 'history_sample.csv', 'rb') as f:
        r = a.c.post('/api/admin/import/', {'file': f}, **a.n)
    assert r.status_code == 200 and len(r.json()['goods']) == 5, r.content
    return f"{r.json()['rows']} rows, {r.json()['used']} used (outliers rejected)"


@test('F04 F11', 'Booking a slot with the length from the model')
def t5():
    s = Session('forwarder')
    booking, w, _ = book(s)
    assert w['minutes'] == 75 and booking['minutes'] == 75 and booking['status'] == 'planned', w
    return f"22 pallets of beverages: {w['total']} min → slot 75 min, {booking['number']}, {booking['dock']}"


@test('F04', 'Data validation: 0 and 67 pallets, foreign vehicle')
def t6():
    s = Session('forwarder')
    codes = [s('post', '/api/slots/', {**cargo(pallets=n), 'date': '2026-10-08'}).status_code for n in (0, 67)]
    foreign = sql("""SELECT p.id FROM vehicles p WHERE p.carrier_id <> (SELECT organisation_id FROM users
                      WHERE role = 'forwarder') LIMIT 1""")[0]
    direction = s('get', '/api/drivers/').json()[0]['id']
    r = s('post', '/api/bookings/', {**cargo(), 'start': '2026-10-09T10:00:00+02:00', 'vehicle': foreign, 'driver': direction})
    assert codes == [400, 400] and r.status_code == 400
    return 'all rejected (400)'


@test('F05 F07', 'Camera: event with an API key, repetition, wrong key')
def t7():
    key = 'camera-test-key'
    sql("UPDATE cameras SET api_key_hash = %s WHERE kind = 'gate'", hashlib.sha256(key.encode()).hexdigest())
    plate, booking = sql("""SELECT p.plate, a.id FROM bookings a JOIN vehicles p ON p.id = a.vehicle_id
                             WHERE a.status = 'planned' AND a.slot_start BETWEEN '2026-10-06 12:00+02' AND '2026-10-06 18:00+02'
                             ORDER BY a.slot_start LIMIT 1""")
    k = Session(HTTP_X_API_KEY=key)
    d = {'type': 'entry', 'plate': plate, 'confidence': 0.97, 'time': '2026-10-06T09:41:00+02:00'}
    a, b = k('post', '/api/camera-events/', d), k('post', '/api/camera-events/', d)
    c = Session(HTTP_X_API_KEY='wrong')('post', '/api/camera-events/', d)
    assert (a.status_code, b.status_code, c.status_code) == (201, 200, 401), (a.content, b.content, c.status_code)
    state = sql('SELECT status FROM bookings WHERE id = %s', booking)[0]
    assert state in ('at_gate', 'in_yard')
    return f'201, repetition ignored, wrong key 401; status {state}'


@test('F06', 'Manual entry confirmation and an unknown vehicle')
def t8():
    o = Session('security')
    plate = next(x for x in o('get', '/api/gate/').json()['expected'] if x['status'] == 'planned')['plate']
    r = o('post', '/api/gate/', {'plate': plate, 'type': 'entry'}).json()
    n = o('post', '/api/gate/', {'plate': 'XX 00000', 'type': 'entry'}).json()
    assert r['booking'] and n['booking'] is None
    alerts = Session('dispatcher')('get', '/api/yard/').json()['alerts']
    assert any('XX 00000' in a['text'] for a in alerts)
    return f"{plate} → {r['booking']['status']}; unknown plate → alert"


@test('F08', 'Team tablet: start, downtime, finish')
def t9():
    b = Session('team_leader')
    dock, booking = sql("SELECT r.number, a.id FROM bookings a JOIN docks r ON r.id = a.dock_id WHERE a.status = 'at_dock' LIMIT 1") or (None, None)
    if not booking:
        import api.demo as demo
        for _ in range(60):
            demo.step(1)
            w = sql("SELECT r.number, a.id FROM bookings a JOIN docks r ON r.id = a.dock_id WHERE a.status = 'at_dock' LIMIT 1")
            if w:
                dock, booking = w
                break
    t = b('get', f'/api/tablet/?dock={dock}').json()
    assert t['current']['id'] == booking
    op = b('post', '/api/operations/', {'booking': booking})
    assert op.status_code == 201, op.content
    op_id = op.json()['id']
    assert b('post', f'/api/operations/{op_id}/downtime/', {'reason': 'no_forklift', 'minutes': 5}).status_code == 201
    sql("UPDATE settings SET value = ((value::timestamptz + interval '40 minutes') AT TIME ZONE 'UTC')::text || '+00:00' WHERE key = 'simulation_time'")
    k = b('patch', f'/api/operations/{op_id}/', {'pallets': 20, 'damages': 1})
    assert k.status_code == 200 and k.json()['minutes'] == 40, k.content
    assert sql('SELECT status FROM bookings WHERE id = %s', booking)[0] == 'finished'
    return f'{dock}: start → 40 min → finish, downtime saved'


@test('F09', 'Recalculation of the time model')
def t10():
    r = Session('manager')('post', '/api/reports/model/').json()
    n = next(x for x in r['goods'] if x['goods'] == 'Beverages')
    assert 2.5 < float(n['per_pallet']) < 2.9, n
    return f"beverages {n['per_pallet']} min/pallet from {n['measurements']} samples"


@test('F10', 'Team report: team B above the 1.20 threshold')
def t11():
    r = Session('manager')('get', '/api/reports/teams/', {'month': '2026-09'}).json()
    flagged = [x['team'] for x in r if x['flagged']]
    assert flagged == ['B'], flagged
    assert Session('team_leader')('get', '/api/team-stats/').status_code == 200
    return 'only B flagged (1.42); the team leader sees team statistics'


@test('F12', 'Delay reported in the portal: rebooking')
def t12():
    s = Session('forwarder')
    booking, _, _ = book(s, day='2026-10-09')
    new_time = (dt.datetime.fromisoformat(booking['start']) + dt.timedelta(hours=3)).isoformat()
    r = s('post', f"/api/bookings/{booking['id']}/delay/", {'new_time': new_time})
    assert r.status_code == 200 and dt.datetime.fromisoformat(r.json()['start']) >= dt.datetime.fromisoformat(new_time), r.content
    return f"{local_time(booking['start']):%H:%M} → {local_time(r.json()['start']):%H:%M}, {r.json()['dock']}"


@test('F13', 'Early arrival: automatic dock assignment')
def t13():
    s = Session('forwarder')
    booking, _, truck = book(s, day='2026-10-12', from_hour=11, pallets=12)
    sql("UPDATE bookings SET status = 'exit' WHERE status IN ('at_dock', 'in_progress')")
    sql("INSERT INTO camera_events (camera_id, kind, plate_read, confidence, event_time) SELECT id, 'entry', %s, 1, '2026-10-12 07:00+02' FROM cameras WHERE kind = 'gate'", truck['plate'])
    st, start = sql("SELECT status, to_char(slot_start AT TIME ZONE 'Europe/Warsaw', 'HH24:MI') FROM bookings WHERE id = %s", booking['id'])
    assert (st, start) == ('at_gate', '07:00'), (st, start)
    return f"slot {local_time(booking['start']):%H:%M}, entry 07:00 → dock from 07:00"


@test('F14', 'Dispatcher: yard view and manual dock change')
def t14():
    d = Session('dispatcher')
    t0 = time.perf_counter()
    p = d('get', '/api/yard/').json()
    ms = (time.perf_counter() - t0) * 1000
    assert len(p['docks']) == 12
    booking, _, _ = book(Session('forwarder'), day='2026-10-14')
    target = next(r for r in p['docks'] if r['number'] == 'R9')
    r = d('post', f"/api/bookings/{booking['id']}/dock/", {'dock': target['id']})
    assert r.status_code == 200 and r.json()['dock'] == 'R9', r.content
    return f"12 docks in {ms:.0f} ms; {booking['dock']} → R9"


@test('F15', 'A driver sees only their own booking')
def t15():
    k = Session('driver')
    b = k('get', '/api/my-slot/').json()['bookings']
    foreign = sql('SELECT id FROM bookings WHERE id <> ALL(%s) ORDER BY id DESC LIMIT 1', [x['id'] for x in b])[0]
    assert b and k('get', f'/api/bookings/{foreign}/status/').status_code == 404
    return f"own {b[0]['number']} (dock {b[0]['dock']}), foreign 404"


@test('F16', 'Penalties are visible to the carrier (own only) and the manager')
def t16():
    s, k = Session('forwarder')('get', '/api/penalties/').json(), Session('manager')('get', '/api/penalties/').json()
    assert len({x['carrier'] for x in s}) <= 1 < len({x['carrier'] for x in k})
    return f'carrier {len(s)} own, manager {len(k)} latest'


@test('F17', 'Monthly PDF report and e-mail delivery')
def t17():
    k = Session('manager')
    t0 = time.perf_counter()
    r = k('get', '/api/reports/monthly.pdf', {'month': '2026-09'})
    seconds = time.perf_counter() - t0
    assert r.status_code == 200 and r.content[:4] == b'%PDF' and seconds < 60
    w = k('post', '/api/reports/send/', {'month': '2026-09'}).json()
    assert w['recipients'] == ['manager@wrolog.example']
    return f'{len(r.content) // 1024} kB in {seconds:.1f} s, sent to the manager'


@test('Security', 'Access without a token and with a role without permission')
def t18():
    urls = ['/api/yard/', '/api/bookings/', '/api/reports/monthly/', '/api/admin/users/', '/api/penalties/']
    assert {Session()('get', a).status_code for a in urls} == {401}
    s = Session('forwarder')
    assert {s('get', a).status_code for a in ['/api/yard/', '/api/reports/monthly/', '/api/admin/users/', '/api/gate/']} == {403}
    return '401 without login, 403 without permission'


@test('Security', 'A carrier cannot see foreign bookings (RLS) or inject SQL')
def t19():
    s = Session('forwarder')
    company = sql("SELECT organisation_id FROM users WHERE role = 'forwarder'")[0]
    foreign = sql('SELECT id FROM bookings WHERE carrier_id <> %s LIMIT 1', company)[0]
    own = sql('SELECT count(*) FROM bookings WHERE carrier_id = %s', company)[0]
    assert s('get', f'/api/bookings/{foreign}/').status_code == 404
    assert s('get', '/api/bookings/').json()['count'] == own
    assert s('get', '/api/bookings/', {'q': "' OR 1=1 --"}).json()['count'] == 0
    return f'sees {own} own, foreign booking 404, SQL injection 0 rows'


@test('Security', 'Headers: CSP, nosniff, frames; a changed token is rejected')
def t20():
    s = Session('forwarder')
    r = s('get', '/api/vehicles/')
    assert "default-src 'self'" in r['Content-Security-Policy'] and r['X-Content-Type-Options'] == 'nosniff'
    t = s.n['HTTP_AUTHORIZATION']
    s.n = {'HTTP_AUTHORIZATION': t[:-4] + ('aaaa' if t[-4:] != 'aaaa' else 'bbbb')}
    assert s('get', '/api/vehicles/').status_code == 401
    return 'headers present, forged token 401'


@test('Speed', 'Free slots, booking, entry and 10 camera events per second')
def t21():
    s = Session('forwarder')
    d = {**cargo(), 'date': '2026-10-13'}
    t0 = time.perf_counter()
    s('post', '/api/slots/', d)
    slots = time.perf_counter() - t0
    k = Session(HTTP_X_API_KEY='camera-test-key')
    t0 = time.perf_counter()
    for i in range(50):
        assert k('post', '/api/camera-events/', {'type': 'entry', 'plate': f'TEST {i:03d}'}).status_code == 201
    pace = 50 / (time.perf_counter() - t0)
    assert slots < 1 and pace > 10, (slots, pace)
    return f'free slots {slots * 1000:.0f} ms, {pace:.0f} events/s'


@test('Goal', 'Model accuracy: trained on July and August, checked on September')
def t22():
    sql("SELECT fn_recalculate_model('2026-09-01 00:00+02', 90)")
    count, accurate, within_buffer = sql("""
        SELECT count(*), round(100.0 * avg((abs(r / t - 1) <= .15)::int), 1), round(100.0 * avg((r <= 1.3 * t)::int), 1)
          FROM (SELECT w.prep_minutes + w.operation_minutes AS r,
                       fn_handling_minutes(w.booking_id, fn_team_coefficient(w.team_id, '2026-09-01 00:00+02')) AS t
                  FROM v_visits w WHERE w.slot_start >= '2026-09-01' AND w.slot_start < '2026-10-01' AND NOT w.breakdown) x""")
    assert accurate >= 80, accurate
    return f'{accurate}% of {count} operations within ±15%, {within_buffer}% fit in T × 1.3'


def main():
    for code, name, f in TESTS:
        t0 = time.perf_counter()
        try:
            result, ok = f(), True
        except Exception as e:
            result, ok = f'ERROR: {type(e).__name__} {e}', False
        RESULTS.append({'requirement': code, 'test': name, 'result': result, 'ok': ok, 'ms': round(1000 * (time.perf_counter() - t0))})
        print('✓' if ok else '✗', code, name, '–', result)
    n = sum(w['ok'] for w in RESULTS)
    print(f'\n{n}/{len(RESULTS)} API tests passed')
    (ROOT / 'tests' / 'api_results.json').write_text(json.dumps(RESULTS, ensure_ascii=False, indent=1), encoding='utf-8')
    connection.close()
    sys.exit(n != len(RESULTS))


if __name__ == '__main__':
    main()
