import hashlib
import io
import secrets
import uuid

from django.conf import settings
import pandas as pd
from django.contrib.auth.hashers import make_password
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from . import models as m
from . import serializers as s
from .database import CENTRE_ID, now, fetch_all, execute
from .account import has_role

COLUMNS = {'goods', 'pallets', 'minutes'}


class Admin(APIView):
    permission_classes = [has_role('admin')]


class Configuration(Admin):
    def get(self, request):
        return Response({
            'centre': s.Centre(m.Centre.objects.get(pk=CENTRE_ID)).data,
            'docks': s.Dock(m.Dock.objects.filter(centre=CENTRE_ID).order_by('id'), many=True).data,
            'limits': fetch_all("""SELECT hour, min(max_trucks) AS trucks FROM hourly_limits
                                    WHERE centre_id = %s GROUP BY 1 ORDER BY 1""", [CENTRE_ID])})

    def patch(self, request):
        d = s.Centre(m.Centre.objects.get(pk=CENTRE_ID), data=request.data.get('centre', {}), partial=True)
        d.is_valid(raise_exception=True)
        d.save()
        for limit in request.data.get('limits', []):
            execute('UPDATE hourly_limits SET max_trucks = %s WHERE centre_id = %s AND hour = %s',
                    [int(limit['trucks']), CENTRE_ID, int(limit['hour'])])
        return self.get(request)


class DockAdmin(Admin):
    def patch(self, request, pk):
        d = s.Dock(m.Dock.objects.get(pk=pk), data=request.data, partial=True)
        d.is_valid(raise_exception=True)
        d.save()
        return Response(d.data)


class Cameras(Admin):
    def get(self, request):
        return Response(fetch_all("""SELECT k.id, k.kind AS type, r.number AS dock, k.active,
                                            left(k.api_key_hash, 8) AS key_hash,
                                            (SELECT max(e.event_time) FROM camera_events e WHERE e.camera_id = k.id) AS last_event
                                       FROM cameras k LEFT JOIN docks r ON r.id = k.dock_id ORDER BY k.id"""))

    def post(self, request):
        key = secrets.token_urlsafe(32)
        camera = m.Camera.objects.get(pk=request.data.get('id'))
        camera.api_key_hash = hashlib.sha256(key.encode()).hexdigest()
        camera.save(update_fields=['api_key_hash'])
        return Response({'id': camera.pk, 'key': key})

    def patch(self, request):
        m.Camera.objects.filter(pk=request.data.get('id')).update(active=bool(request.data.get('active')))
        return self.get(request)


class Users(Admin):
    def get(self, request):
        return Response({
            'users': fetch_all("""SELECT u.id, u.email, u.role, u.active, o.name AS organisation,
                                         coalesce(k.totp_enabled, false) AS totp, k.locked_until
                                    FROM users u JOIN organisations o ON o.id = u.organisation_id
                                    LEFT JOIN accounts k ON k.user_id = u.id ORDER BY o.kind DESC, u.id"""),
            'organisations': fetch_all('SELECT id, name, kind AS type FROM organisations ORDER BY kind DESC, name')})

    def post(self, request):
        d = s.NewUser(data=request.data)
        d.is_valid(raise_exception=True)
        d = d.validated_data
        operator = m.Organisation.objects.get(pk=d['organisation']).kind == 'operator'
        if operator == (d['role'] in ('forwarder', 'driver')):
            return Response({'detail': 'This role does not match the organisation'}, status=400)
        u = m.UserAccount.objects.create(organisation_id=d['organisation'], keycloak_id=uuid.uuid4(),
                                         email=d['email'].lower(), role=d['role'], active=True)
        execute('INSERT INTO accounts (user_id, password_hash) VALUES (%s, %s)', [u.pk, make_password(d['password'])])
        return Response({'id': u.pk}, status=201)

    def patch(self, request):
        if request.data.get('id') == request.user.id:
            return Response({'detail': 'You cannot deactivate your own account'}, status=409)
        m.UserAccount.objects.filter(pk=request.data.get('id')).update(active=bool(request.data.get('active')))
        if request.data.get('active'):
            execute('UPDATE accounts SET failed_attempts = 0, locked_until = NULL WHERE user_id = %s', [request.data['id']])
        return self.get(request)


class HistoryImport(Admin):
    parser_classes = [MultiPartParser]

    def post(self, request):
        file = request.FILES.get('file')
        if file and file.size > settings.DATA_UPLOAD_MAX_MEMORY_SIZE:
            return Response({'detail': 'The file is larger than 5 MB'}, status=400)
        if not file:
            return Response({'detail': 'Choose a CSV or Excel file'}, status=400)
        try:
            data = pd.read_excel(io.BytesIO(file.read())) if file.name.lower().endswith(('.xlsx', '.xls')) \
                else pd.read_csv(io.BytesIO(file.read()), sep=None, engine='python')
        except Exception:
            return Response({'detail': 'The file cannot be read'}, status=400)
        data.columns = [str(k).strip().lower() for k in data.columns]
        if not COLUMNS <= set(data.columns):
            return Response({'detail': 'Required columns: goods, pallets, minutes'}, status=400)
        total = len(data)
        for k in ('pallets', 'minutes'):
            data[k] = pd.to_numeric(data[k], errors='coerce')
        data = data[(data.pallets > 0) & (data.pallets <= 66) & (data.minutes > 0)].copy()
        data['mpp'] = data.minutes / data.pallets
        data = data[data.mpp <= 3 * data.groupby('goods').mpp.transform('median')]
        goods = {t.name: t for t in m.Goods.objects.all()}
        result = []
        for name, g in data.groupby('goods'):
            if name in goods and 0 < g.mpp.mean() < 100:
                previous_value = goods[name].default_min_per_pallet
                m.Goods.objects.filter(name=name).update(default_min_per_pallet=round(g.mpp.mean(), 2))
                result.append({'goods': name, 'rows': len(g), 'before': previous_value, 'after': round(float(g.mpp.mean()), 2)})
        return Response({'rows': total, 'used': sum(w['rows'] for w in result), 'goods': result})


class Audit(Admin):
    def get(self, request):
        return Response(fetch_all("""SELECT id, table_name AS "table", operation, user_name AS "user", changed_at AS "time",
                                            coalesce(new_data->>'number', new_data->>'id', old_data->>'id') AS record
                                       FROM audit_log ORDER BY id DESC LIMIT 100"""))


class Shifts(Admin):
    def get(self, request):
        day = request.GET.get('date') or now().date()
        return Response({
            'date': day,
            'teams': fetch_all("""SELECT b.id, b.name, string_agg(p.first_name || ' ' || p.last_name, ', ' ORDER BY p.id) AS members
                                    FROM teams b LEFT JOIN team_members s ON s.team_id = b.id AND s.until IS NULL
                                    LEFT JOIN workers p ON p.id = s.worker_id GROUP BY b.id ORDER BY b.name"""),
            'schedule': fetch_all("""SELECT r.id AS dock_id, r.number AS dock, x.shift, x.team_id AS team
                                       FROM team_schedule x JOIN docks r ON r.id = x.dock_id
                                      WHERE x.work_date = %s ORDER BY r.id, x.shift""", [day])})

    def patch(self, request):
        d = request.data
        execute("""INSERT INTO team_schedule (dock_id, work_date, shift, team_id) VALUES (%s, %s, %s, %s)
                   ON CONFLICT (dock_id, work_date, shift) DO UPDATE SET team_id = EXCLUDED.team_id""",
                [d.get('dock_id'), d.get('date'), d.get('shift'), d.get('team')])
        return Response({'saved': True})


class DictionaryAdmin(Admin):
    def get(self, request):
        return Response({
            'goods': fetch_all('SELECT id, name, cold, default_min_per_pallet AS minutes FROM goods ORDER BY id'),
            'countries': fetch_all('SELECT code, name, default_doc_minutes AS minutes FROM countries ORDER BY code')})

    def patch(self, request):
        if 'code' in request.data:
            execute('UPDATE countries SET default_doc_minutes = %s WHERE code = %s', [request.data.get('minutes'), request.data['code']])
        else:
            execute('UPDATE goods SET default_min_per_pallet = %s WHERE id = %s', [request.data.get('minutes'), request.data.get('id')])
        return self.get(request)
