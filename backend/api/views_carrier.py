import json

from rest_framework import viewsets
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from . import models as m
from . import serializers as s
from .database import CENTRE_ID, now, fetch_value, fetch_one, fetch_all
from .account import has_role

BOOKING_SQL = """
SELECT a.id, a.number, a.status, a.direction, a.slot_start AS start, a.slot_end AS "end",
       a.planned_minutes AS minutes, r.number AS dock, o.name AS carrier, o.country_code AS country,
       {vehicle} AS plate, {driver} AS driver,
       (SELECT string_agg(p.pallet_count || ' × ' || t.name, ', ') FROM cargo_lines p JOIN goods t ON t.id = p.goods_id
         WHERE p.booking_id = a.id) AS cargo,
       EXISTS (SELECT 1 FROM delay_reports z WHERE z.booking_id = a.id) AS delayed
  FROM bookings a
  JOIN docks r ON r.id = a.dock_id
  JOIN organisations o ON o.id = a.carrier_id
  {joins}
"""
FULL_SQL = BOOKING_SQL.format(vehicle='v.plate', driver='k.full_name',
                              joins='JOIN vehicles v ON v.id = a.vehicle_id JOIN drivers k ON k.id = a.driver_id')
NO_DRIVER_SQL = BOOKING_SQL.format(vehicle='v.plate', driver='NULL',
                                   joins='JOIN vehicles v ON v.id = a.vehicle_id')


def lines(data):
    return json.dumps([dict(p) for p in data['cargo']])


class Dictionaries(APIView):
    def get(self, request):
        return Response({
            'goods': [{'id': t.id, 'name': t.name, 'cold': t.cold} for t in m.Goods.objects.order_by('id')],
            'pallet_types': fetch_all('SELECT code, name FROM pallet_types ORDER BY code'),
            'reasons': fetch_all('SELECT code, name FROM downtime_reasons'),
            'docks': s.Dock(m.Dock.objects.filter(centre=CENTRE_ID).order_by('id'), many=True).data,
            'centre': s.Centre(m.Centre.objects.get(pk=CENTRE_ID)).data,
            'now': now(),
        })


class FreeSlots(APIView):
    permission_classes = [has_role('forwarder')]

    def post(self, request):
        d = s.SlotSearch(data=request.data)
        d.is_valid(raise_exception=True)
        d = d.validated_data
        cargo = lines(d)
        estimate = fetch_one("""SELECT fn_document_minutes(o.country_code) AS documents,
                                       fn_minutes_for_lines(o.country_code, %s, %s) AS total
                                  FROM organisations o WHERE o.id = %s""", [d['direction'], cargo, request.user.organisation_id])
        for p in d['cargo']:
            p['min'] = fetch_value('SELECT fn_min_per_pallet(%s, %s, %s)', [p['goods_id'], d['direction'], p['pallet_type']])
        slots = fetch_all("""SELECT slot_start AS start, slot_end AS "end", dock, booked, hour_limit AS "limit"
                               FROM fn_free_slots(%s, %s, %s, %s, %s, %s)""",
                          [CENTRE_ID, request.user.organisation_id, d['direction'], d['date'], cargo, now()])
        return Response({'documents': estimate['documents'], 'total': estimate['total'],
                         'lines': [{'pallets': p['pallet_count'], 'per_pallet': p['min']} for p in d['cargo']],
                         'minutes': int((slots[0]['end'] - slots[0]['start']).total_seconds() // 60) if slots else None,
                         'slots': slots})


class Bookings(APIView):
    permission_classes = [has_role('forwarder', 'dispatcher', 'manager', 'admin')]

    def get(self, request):
        conditions, params = ['true'], []
        if request.GET.get('date'):
            conditions.append("(a.slot_start AT TIME ZONE 'Europe/Warsaw')::date = %s::date")
            params.append(request.GET['date'])
        if request.GET.get('status'):
            conditions.append('a.status = %s')
            params.append(request.GET['status'])
        if request.GET.get('q'):
            conditions.append('(a.number ILIKE %s OR v.plate ILIKE %s OR o.name ILIKE %s)')
            params += [f"%{request.GET['q']}%"] * 3
        page = max(0, int(request.GET.get('page', 0) or 0))
        sql = FULL_SQL + ' WHERE ' + ' AND '.join(conditions)
        order = 'ASC' if request.GET.get('date') else 'DESC'
        return Response({'count': fetch_value(f'SELECT count(*) FROM ({sql}) q', params),
                         'results': fetch_all(sql + f' ORDER BY a.slot_start {order}, a.id LIMIT 50 OFFSET {page * 50}', params)})

    def post(self, request):
        if request.user.role != 'forwarder':
            return Response({'detail': 'Not allowed for your role'}, status=403)
        d = s.BookingRequest(data=request.data)
        d.is_valid(raise_exception=True)
        d = d.validated_data
        if not m.Vehicle.objects.filter(pk=d['vehicle']).exists() or not m.Driver.objects.filter(pk=d['driver']).exists():
            return Response({'detail': 'Choose your own vehicle and driver'}, status=400)
        booking = fetch_value('SELECT fn_book_slot(%s, %s, %s, %s, %s, %s, %s)',
                              [CENTRE_ID, request.user.organisation_id, d['vehicle'], d['driver'], d['direction'], d['start'], lines(d)])
        return Response(fetch_one(FULL_SQL + ' WHERE a.id = %s', [booking]), status=201)


def find_booking(pk, user):
    sql = FULL_SQL if user.role not in ('driver', 'security', 'team_leader') else NO_DRIVER_SQL
    w = fetch_one(sql + ' WHERE a.id = %s', [pk])
    if not w:
        raise NotFound('Booking not found')
    return w


class Booking(APIView):
    permission_classes = [has_role('forwarder', 'dispatcher', 'manager', 'admin')]

    def get(self, request, pk):
        w = find_booking(pk, request.user)
        w['history'] = fetch_all("""SELECT to_status AS status, changed_at AS "time", user_name AS "user" FROM status_history
                                     WHERE booking_id = %s ORDER BY id""", [pk])
        return Response(w)


class Status(APIView):
    def get(self, request, pk):
        w = find_booking(pk, request.user)
        return Response({k: w[k] for k in ('id', 'number', 'status', 'start', 'end', 'dock')})


class DelayReport(APIView):
    permission_classes = [has_role('forwarder', 'driver')]

    def post(self, request, pk):
        old = find_booking(pk, request.user)
        d = s.Delay(data=request.data)
        d.is_valid(raise_exception=True)
        if d.validated_data['new_time'] <= now():
            return Response({'detail': 'The new arrival time must be in the future'}, status=400)
        fetch_value('SELECT fn_report_delay(%s, %s, %s)', [pk, d.validated_data['new_time'], now()])
        return Response({'old_start': old['start'], 'old_dock': old['dock'], **find_booking(pk, request.user)})


class MySlot(APIView):
    permission_classes = [has_role('driver')]

    def get(self, request):
        w = fetch_all(NO_DRIVER_SQL + """ WHERE a.status NOT IN ('exit', 'no_show', 'rejected', 'cancelled')
                                            AND a.slot_start >= %s - interval '1 day' ORDER BY a.slot_start LIMIT 3""", [now()])
        return Response({'now': now(), 'bookings': w})


class Penalties(APIView):
    permission_classes = [has_role('forwarder', 'manager', 'admin')]

    def get(self, request):
        return Response(fetch_all("""SELECT k.id, k.kind AS type, k.charged_at AS charged, k.status, a.number,
                                            a.slot_start AS start, o.name AS carrier, v.plate
                                       FROM penalties k JOIN bookings a ON a.id = k.booking_id
                                       JOIN organisations o ON o.id = a.carrier_id JOIN vehicles v ON v.id = a.vehicle_id
                                      ORDER BY k.charged_at DESC LIMIT 200"""))


class OwnRecords(viewsets.ModelViewSet):
    permission_classes = [has_role('forwarder')]
    http_method_names = ['get', 'post', 'patch']

    def perform_create(self, serializer):
        serializer.save(carrier_id=self.request.user.organisation_id)


class Vehicles(OwnRecords):
    queryset = m.Vehicle.objects.order_by('plate')
    serializer_class = s.Vehicle


class Drivers(OwnRecords):
    queryset = m.Driver.objects.order_by('full_name')
    serializer_class = s.Driver
