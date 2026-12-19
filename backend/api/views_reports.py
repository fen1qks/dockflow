import csv

from django.core.mail import EmailMessage
from django.http import HttpResponse
from rest_framework.response import Response
from rest_framework.views import APIView

from . import models as m
from . import reports
from .database import CENTRE_ID, now, fetch_all, execute
from .account import has_role
from .report_pdf import build


def pdf(start):
    c = m.Centre.objects.get(pk=CENTRE_ID)
    return build(reports.report(start), f'{c.name}, {c.address}', reports.carriers(start, reports.next_month(start)))


def send_report(start):
    recipients = [w['email'] for w in fetch_all("SELECT email FROM users WHERE role = 'manager' AND active")]
    message = EmailMessage(f'DockFlow monthly report {start:%B %Y}', 'The monthly report is attached.', to=recipients)
    message.attach(f'dockflow-{start:%Y-%m}.pdf', pdf(start), 'application/pdf')
    message.send()
    execute("""INSERT INTO sent_reports VALUES (%s, %s, %s)
               ON CONFLICT (month) DO UPDATE SET sent_at = EXCLUDED.sent_at, recipients = EXCLUDED.recipients""",
            [start, now(), ', '.join(recipients)])
    return recipients


class ReportView(APIView):
    permission_classes = [has_role('manager')]


class Dashboard(ReportView):
    def get(self, request):
        start = reports.month(request.GET.get('month'))
        end = reports.next_month(start)
        return Response({
            'month': start, 'kpi': reports.indicators(start, end),
            'days': fetch_all("""SELECT day, bookings, avg_stay_minutes AS stay, no_show FROM v_daily_kpi
                                  WHERE day >= %s AND day < %s ORDER BY day""", [start, end]),
            'hours': fetch_all("""SELECT extract(hour FROM entry AT TIME ZONE 'Europe/Warsaw')::int AS hour,
                                         round(count(*)::numeric / count(DISTINCT entry::date), 1) AS arrivals,
                                         round(avg(waiting_minutes)::numeric, 0) AS waiting
                                    FROM v_visits WHERE slot_start >= %s AND slot_start < %s GROUP BY 1 ORDER BY 1""", [start, end]),
            'months': [w['m'] for w in fetch_all("""SELECT to_char(month, 'YYYY-MM') AS m FROM team_coefficients
                                                     WHERE operation_count >= 30 GROUP BY 1 ORDER BY 1 DESC""")]})


class MonthlyReport(ReportView):
    def get(self, request):
        start = reports.month(request.GET.get('month'))
        r = reports.report(start)
        r['sent'] = fetch_all('SELECT sent_at AS sent, recipients FROM sent_reports WHERE month = %s', [start])
        return Response(r)


class TeamsReport(ReportView):
    def get(self, request):
        return Response(reports.teams(reports.month(request.GET.get('month'))))


class MonthlyPdf(ReportView):
    def get(self, request):
        start = reports.month(request.GET.get('month'))
        response = HttpResponse(pdf(start), content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="dockflow-{start:%Y-%m}.pdf"'
        return response


class SendReport(ReportView):
    def post(self, request):
        return Response({'recipients': send_report(reports.month(request.data.get('month')))})


class CarriersReport(ReportView):
    def get(self, request):
        start = reports.month(request.GET.get('month'))
        return Response(reports.carriers(start, reports.next_month(start)))


class TimeModel(ReportView):
    def get(self, request):
        return Response(reports.model())

    def post(self, request):
        execute('SELECT fn_recalculate_model(%s, 90)', [now()])
        return Response(reports.model())


class ExportCsv(ReportView):
    def get(self, request):
        start = reports.month(request.GET.get('month'))
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="dockflow-visits-{start:%Y-%m}.csv"'
        response.write('﻿')
        w = csv.writer(response, delimiter=';')
        w.writerow(['booking', 'country', 'direction', 'team', 'shift', 'slot_start', 'gate_in', 'docked', 'op_start', 'op_end',
                    'gate_out', 'waiting_min', 'preparation_min', 'operation_min', 'stay_min', 'pallets', 'breakdown'])
        for r in fetch_all("""SELECT a.number, v.country_code, v.direction, b.name, v.shift, v.slot_start, v.entry, v.docked,
                                     v.start, v.finish, v.exit, round(v.waiting_minutes::numeric, 1) AS o,
                                     round(v.prep_minutes::numeric, 1) AS p, round(v.operation_minutes::numeric, 1) AS q,
                                     round(v.stay_minutes::numeric, 1) AS s, v.pallets_handled, v.breakdown
                                FROM v_visits v JOIN bookings a ON a.id = v.booking_id JOIN teams b ON b.id = v.team_id
                               WHERE v.slot_start >= %s AND v.slot_start < %s ORDER BY v.slot_start""", [start, reports.next_month(start)]):
            w.writerow([x.strftime('%Y-%m-%d %H:%M') if hasattr(x, 'strftime') else x for x in r.values()])
        return response
