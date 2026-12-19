import json

from django.conf import settings
from django.db import connection
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from . import serializers as s
from .database import CENTRE_ID, TZ, now, fetch_value, fetch_one, fetch_all, execute
from .account import has_role

AT_DOCK_SQL = """
SELECT a.id, a.number, a.status, a.dock_id, v.plate, o.name AS carrier, o.country_code AS country,
       a.direction, a.slot_start AS start, a.planned_minutes AS minutes,
       (SELECT string_agg(p.pallet_count || ' × ' || t.name, ', ') FROM cargo_lines p JOIN goods t ON t.id = p.goods_id
         WHERE p.booking_id = a.id) AS cargo,
       (SELECT sum(p.pallet_count) FROM cargo_lines p WHERE p.booking_id = a.id) AS pallets,
       (SELECT max(e.event_time) FROM camera_events e WHERE e.booking_id = a.id AND e.kind = 'docked') AS docked,
       op.id AS operation, op.start AS started, op.finish AS finished, op.pallets_handled AS pallets_done,
       op.damages, coalesce(b.name, g.name) AS team
  FROM bookings a
  JOIN vehicles v ON v.id = a.vehicle_id
  JOIN organisations o ON o.id = a.carrier_id
  LEFT JOIN dock_operations op ON op.booking_id = a.id
  LEFT JOIN teams b ON b.id = op.team_id
  LEFT JOIN teams g ON g.id = fn_team_at_dock(a.dock_id, fn_now())
"""
WAITING_SQL = """
SELECT a.id, a.number, a.status, v.plate, o.name AS carrier, o.country_code AS country,
       a.slot_start AS start, a.planned_minutes AS minutes, r.number AS dock, w.entry AS arrived,
       ceil(fn_handling_minutes(a.id) * (1 + c.buffer_percent / 100.0)) AS needs,
       EXISTS (SELECT 1 FROM delay_reports z WHERE z.booking_id = a.id) AS delayed
  FROM bookings a
  JOIN vehicles v ON v.id = a.vehicle_id
  JOIN organisations o ON o.id = a.carrier_id
  JOIN docks r ON r.id = a.dock_id
  JOIN centres c ON c.id = a.centre_id
  LEFT JOIN LATERAL (SELECT min(e.event_time) AS entry FROM camera_events e WHERE e.booking_id = a.id AND e.kind = 'entry') w ON true
 WHERE a.status IN ('at_gate', 'in_yard', 'waiting_list')
 ORDER BY a.status = 'waiting_list' DESC, w.entry
"""


def alerts(t):
    result = []
    for r in fetch_all("""SELECT r.number AS dock, v.plate,
                                 round(100 * extract(epoch FROM fn_now() - z.docked_at) / 60 / a.planned_minutes) AS pct
                            FROM bookings a JOIN docks r ON r.id = a.dock_id JOIN vehicles v ON v.id = a.vehicle_id
                            JOIN centres c ON c.id = a.centre_id
                            JOIN LATERAL (SELECT max(event_time) AS docked_at FROM camera_events e
                                           WHERE e.booking_id = a.id AND e.kind = 'docked') z ON true
                           WHERE a.status IN ('at_dock', 'in_progress')
                             AND extract(epoch FROM fn_now() - z.docked_at) / 60 > a.planned_minutes * (1 + c.buffer_percent / 100.0)"""):
        result.append({'level': 'high', 'kind': 'overrun', 'text': f"{r['dock']}: {r['plate']} at {r['pct']}% of plan", 'time': t})
    for r in fetch_all("""SELECT e.plate_read AS plate, max(e.event_time) AS event_time FROM camera_events e
                           WHERE e.booking_id IS NULL AND e.kind = 'entry' AND e.event_time > fn_now() - interval '12 hours'
                           GROUP BY e.plate_read ORDER BY 2 DESC LIMIT 10"""):
        result.append({'level': 'medium', 'kind': 'unknown', 'text': f"Gate: unknown vehicle {r['plate']}", 'time': r['event_time']})
    for r in fetch_all("""SELECT a.number, o.name, k.kind, k.charged_at FROM penalties k JOIN bookings a ON a.id = k.booking_id
                            JOIN organisations o ON o.id = a.carrier_id
                           WHERE k.charged_at > fn_now() - interval '12 hours' ORDER BY k.charged_at DESC LIMIT 15"""):
        label = 'No-show' if r['kind'] == 'no_show' else 'Late, not reported'
        result.append({'level': 'low', 'kind': r['kind'], 'text': f"{label}: {r['number']} · {r['name']}", 'time': r['charged_at']})
    return result


class Yard(APIView):
    permission_classes = [has_role('dispatcher')]

    def get(self, request):
        t = now()
        booked = {}
        for a in fetch_all(AT_DOCK_SQL + """ WHERE a.status IN ('at_dock', 'in_progress')
                                                OR (a.status = 'finished' AND NOT EXISTS (SELECT 1 FROM camera_events e
                                                     WHERE e.booking_id = a.id AND e.kind = 'undocked'))"""):
            a['percent'] = round(100 * (t - a['docked']).total_seconds() / 60 / a['minutes']) if a['docked'] else 0
            booked[a['dock_id']] = a
        docks = fetch_all("""SELECT r.id, r.number, r.cold, r.active, b.name AS team,
                                    (SELECT min(a.slot_start) FROM bookings a WHERE a.dock_id = r.id
                                        AND a.status IN ('planned', 'at_gate', 'in_yard')
                                        AND a.slot_start > fn_now() - interval '30 minutes'
                                        AND a.slot_start < fn_now() + interval '1 day') AS next
                               FROM docks r LEFT JOIN teams b ON b.id = fn_team_at_dock(r.id, fn_now())
                              WHERE r.centre_id = %s ORDER BY r.id""", [CENTRE_ID])
        for r in docks:
            r['truck'] = booked.get(r['id'])
        counters = fetch_one("""SELECT count(*) AS total, count(*) FILTER (WHERE status = 'exit') AS done,
                                       count(*) FILTER (WHERE status = 'no_show') AS no_show,
                                       count(*) FILTER (WHERE status = 'planned') AS expected
                                  FROM bookings WHERE (slot_start AT TIME ZONE 'Europe/Warsaw')::date = %s""", [t.date()])
        return Response({'now': t, 'docks': docks, 'yard': fetch_all(WAITING_SQL), 'alerts': alerts(t), 'today': counters})


class DockChange(APIView):
    permission_classes = [has_role('dispatcher')]

    def post(self, request, pk):
        if not fetch_one('SELECT id FROM bookings WHERE id = %s', [pk]):
            raise NotFound('Booking not found')
        if request.data.get('dock'):
            execute('SELECT fn_change_dock(%s, %s, %s)', [pk, int(request.data['dock']), now()])
        else:
            if fetch_value('SELECT fn_assign_dock(%s, %s)', [pk, now()]) is None:
                return Response({'detail': 'No dock with a sufficient gap right now'}, status=409)
            execute("UPDATE bookings SET status = 'at_gate' WHERE id = %s", [pk])
        return Response(fetch_one("""SELECT a.id, r.number AS dock, a.slot_start AS start, a.slot_end AS "end" FROM bookings a
                                       JOIN docks r ON r.id = a.dock_id WHERE a.id = %s""", [pk]))


class Gate(APIView):
    permission_classes = [has_role('security', 'dispatcher')]

    def get(self, request):
        t = now()
        expected = fetch_all("""SELECT a.id, a.number, v.plate, o.name AS carrier,
                                       o.country_code AS country, a.slot_start AS start, r.number AS dock, a.status
                                  FROM bookings a JOIN vehicles v ON v.id = a.vehicle_id JOIN docks r ON r.id = a.dock_id
                                  JOIN organisations o ON o.id = a.carrier_id
                                 WHERE (a.slot_start AT TIME ZONE 'Europe/Warsaw')::date = %s
                                   AND a.status IN ('planned', 'finished') ORDER BY a.status = 'planned', a.slot_start""", [t.date()])
        readings = fetch_all("""SELECT e.id, e.kind AS type, e.plate_read AS plate, e.confidence, e.event_time AS "time",
                                       a.number, r.number AS dock, a.status
                                  FROM camera_events e JOIN cameras k ON k.id = e.camera_id AND k.kind = 'gate'
                                  LEFT JOIN bookings a ON a.id = e.booking_id LEFT JOIN docks r ON r.id = a.dock_id
                                 WHERE e.event_time > %s - interval '12 hours' ORDER BY e.event_time DESC, e.id DESC LIMIT 25""", [t])
        return Response({'now': t, 'expected': expected, 'events': readings})

    def post(self, request):
        d = s.Gate(data=request.data)
        d.is_valid(raise_exception=True)
        plate = d.validated_data['plate'].strip().upper()
        gate = fetch_value("SELECT id FROM cameras WHERE centre_id = %s AND kind = 'gate'", [CENTRE_ID])
        execute("""INSERT INTO camera_events (camera_id, kind, plate_read, confidence, event_time) VALUES (%s, %s, %s, 1, %s)
                   ON CONFLICT DO NOTHING""", [gate, d.validated_data['type'], plate, now()])
        w = fetch_one("""SELECT a.id, a.number, a.status, r.number AS dock, a.slot_start AS start, a.slot_end AS "end"
                           FROM camera_events e JOIN bookings a ON a.id = e.booking_id JOIN docks r ON r.id = a.dock_id
                          WHERE e.plate_read = %s AND e.camera_id = %s ORDER BY e.id DESC LIMIT 1""", [plate, gate])
        return Response({'plate': plate, 'booking': w}, status=201)


class CameraEvents(APIView):
    permission_classes = [has_role('camera')]
    throttle_scope = 'camera'

    def get_throttles(self):
        from rest_framework.throttling import ScopedRateThrottle
        return [ScopedRateThrottle()]

    def post(self, request):
        d = s.CameraEvent(data=request.data)
        d.is_valid(raise_exception=True)
        d = d.validated_data
        n = execute("""INSERT INTO camera_events (camera_id, kind, plate_read, confidence, event_time, photo_url)
                       VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
                    [request.user.id, d['type'], d['plate'].strip().upper(), d['confidence'],
                     d.get('time') or now(), d.get('photo_url')])
        return Response({'accepted': bool(n)}, status=201 if n else 200)


class Tablet(APIView):
    permission_classes = [has_role('team_leader')]

    def get(self, request):
        r = fetch_one("""SELECT r.id, r.number, r.cold, b.name AS team, b.id AS team_id FROM docks r
                           LEFT JOIN teams b ON b.id = fn_team_at_dock(r.id, fn_now())
                          WHERE r.centre_id = %s AND r.number = %s""", [CENTRE_ID, request.GET.get('dock', 'R1')])
        if not r:
            raise NotFound('Unknown dock')
        t = now()
        current = fetch_one(AT_DOCK_SQL + """ WHERE a.dock_id = %s AND a.status IN ('at_dock', 'in_progress')
                                               ORDER BY a.slot_start LIMIT 1""", [r['id']])
        if current:
            current['downtimes'] = fetch_all("""SELECT reason_code AS reason, since AS "from", until AS "to" FROM downtimes
                                                 WHERE operation_id = %s ORDER BY since""", [current['operation']])
        upcoming = fetch_all("""SELECT a.number, v.plate, a.slot_start AS start, a.status
                                  FROM bookings a JOIN vehicles v ON v.id = a.vehicle_id
                                 WHERE a.dock_id = %s AND a.status IN ('planned', 'at_gate', 'in_yard')
                                   AND a.slot_start BETWEEN %s - interval '30 minutes' AND %s + interval '12 hours'
                                 ORDER BY a.slot_start LIMIT 4""", [r['id'], t, t])
        return Response({'now': t, 'dock': r, 'shift': 1 if t.hour < 14 else 2, 'current': current, 'next': upcoming})


class Operations(APIView):
    permission_classes = [has_role('team_leader')]

    def post(self, request):
        a = fetch_one('SELECT id, dock_id, status FROM bookings WHERE id = %s', [request.data.get('booking')])
        if not a or a['status'] != 'at_dock':
            return Response({'detail': 'The truck is not at the dock'}, status=409)
        t = now()
        team = fetch_value('SELECT fn_team_at_dock(%s, %s)', [a['dock_id'], t])
        if not team:
            return Response({'detail': 'No team is assigned to this dock now'}, status=409)
        new_id = fetch_value('INSERT INTO dock_operations (booking_id, team_id, start) VALUES (%s, %s, %s) RETURNING id',
                             [a['id'], team, t])
        return Response({'id': new_id, 'started': t}, status=201)


class Operation(APIView):
    permission_classes = [has_role('team_leader')]

    def patch(self, request, pk):
        d = s.OperationEnd(data=request.data)
        d.is_valid(raise_exception=True)
        d = d.validated_data
        start = fetch_value('SELECT start FROM dock_operations WHERE id = %s AND finish IS NULL', [pk])
        if not start:
            return Response({'detail': 'The operation is already closed'}, status=409)
        t = now()
        if t <= start:
            return Response({'detail': 'The operation has just started'}, status=409)
        execute("""UPDATE dock_operations SET finish = %s, pallets_handled = %s, damages = %s, breakdown = %s
                    WHERE id = %s""", [t, d['pallets'], d['damages'], d['breakdown'], pk])
        return Response({'id': pk, 'minutes': round((t - start).total_seconds() / 60)})


class Downtimes(APIView):
    permission_classes = [has_role('team_leader')]

    def post(self, request, pk):
        d = s.Downtime(data=request.data)
        d.is_valid(raise_exception=True)
        t = now()
        execute("""INSERT INTO downtimes (operation_id, reason_code, since, until)
                   VALUES (%s, %s, %s - make_interval(mins => %s), %s)""",
                [pk, d.validated_data['reason'], t, d.validated_data['minutes'], t])
        return Response({'saved': True}, status=201)


class TeamStats(APIView):
    permission_classes = [has_role('team_leader', 'manager')]

    def get(self, request):
        return Response(fetch_all("""SELECT b.name AS team, w.month, w.coefficient,
                                            w.operation_count AS operations
                                       FROM team_coefficients w JOIN teams b ON b.id = w.team_id
                                      WHERE w.operation_count >= 30 ORDER BY b.name, w.month"""))


class Clock(APIView):
    permission_classes = []

    def get(self, request):
        with connection.cursor() as cur:
            cur.execute("SELECT key, value FROM settings")
            u = dict(cur.fetchall())
        if not settings.DEMO or 'simulation_time' not in u:
            return Response({'demo': False})
        accounts = json.loads((settings.ROOT / 'simulator' / 'demo_accounts.json').read_text(encoding='utf-8'))
        return Response({'demo': True, 'now': u['simulation_time'], 'manual_dock': u.get('manual_dock', ''),
                         'password': accounts['password'],
                         'accounts': [{'email': k['email'], 'role': k['role'], 'label': k['label']} for k in accounts['accounts']]})


class SimulationStep(APIView):
    permission_classes = [has_role('admin', 'manager', 'dispatcher', 'security', 'team_leader', 'forwarder', 'driver')]

    def post(self, request):
        if not settings.DEMO:
            raise NotFound()
        from .demo import step, set_manual_dock, reset
        if request.data.get('reset'):
            return Response({'now': reset()})
        if 'manual_dock' in request.data:
            set_manual_dock(request.data['manual_dock'])
        minutes = min(240, max(0, int(request.data.get('minutes', 0))))
        return Response({'now': step(minutes).astimezone(TZ)})
