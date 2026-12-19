import logging
import time

from django.core.management.base import BaseCommand
from django.db import Error

from api import reports
from api.database import CENTRE_ID, context, now, fetch_one, execute
from api.views_reports import send_report

log = logging.getLogger('dockflow')


def run_jobs():
    with context('admin'):
        if not fetch_one("SELECT 1 AS x FROM settings WHERE key = 'simulation_time'"):
            t = now()
            execute('SELECT fn_mark_no_show(%s)', [t])
            for f in ('fn_process_overruns', 'fn_process_waiting', 'fn_rebook_waiting'):
                execute(f'SELECT {f}(%s, %s)', [CENTRE_ID, t])
    with context('manager'):
        previous = reports.fetch_value("SELECT (date_trunc('month', fn_now()) - interval '1 month')::date")
        if not fetch_one('SELECT 1 AS x FROM sent_reports WHERE month = %s', [previous]) \
                and reports.indicators(previous, reports.next_month(previous))['operations']:
            execute('SELECT fn_recalculate_model(%s, 90)', [now()])
            log.info('report %s sent to: %s', previous, ', '.join(send_report(previous)))


class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true')

    def handle(self, *args, **options):
        while True:
            try:
                run_jobs()
            except Error as e:
                log.error('jobs: %s', e)
            if options['once']:
                return
            time.sleep(60)
