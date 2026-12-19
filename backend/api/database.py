import datetime as dt
import zoneinfo
from contextlib import contextmanager

from django.conf import settings
from django.db import connection, transaction

TZ = zoneinfo.ZoneInfo('Europe/Warsaw')
CENTRE_ID = 1
ROLE = {
    'admin': 'df_admin', 'manager': 'df_manager', 'dispatcher': 'df_dispatcher', 'security': 'df_security',
    'team_leader': 'df_team_leader', 'forwarder': 'df_forwarder', 'driver': 'df_driver', 'camera': 'df_camera',
}


def fetch_all(sql, params=()):
    with connection.cursor() as cur:
        cur.execute(sql, params)
        names = [k.name for k in cur.description]
        return [dict(zip(names, w)) for w in cur.fetchall()]


def fetch_one(sql, params=()):
    result = fetch_all(sql, params)
    return result[0] if result else None


def fetch_value(sql, params=()):
    with connection.cursor() as cur:
        cur.execute(sql, params)
        w = cur.fetchone()
        return w[0] if w else None


def execute(sql, params=()):
    with connection.cursor() as cur:
        cur.execute(sql, params)
        return cur.rowcount


def set_context(role, organisation, user, driver=None):
    with connection.cursor() as cur:
        cur.execute("SELECT set_config('dockflow.org_id', %s, true), set_config('dockflow.user', %s, true), "
                    "set_config('dockflow.driver_id', %s, true)",
                    [str(organisation), user, str(driver or '')])
        cur.execute('SELECT value FROM settings WHERE key = %s', ['simulation_time'])
        w = cur.fetchone()
        clock = dt.datetime.fromisoformat(w[0]) if w and settings.DEMO else dt.datetime.now(TZ)
        cur.execute("SELECT set_config('dockflow.now', %s, true)", [clock.isoformat()])
        cur.execute(f'SET LOCAL ROLE {ROLE[role]}')


@contextmanager
def context(role, organisation=1, user='system'):
    with transaction.atomic():
        set_context(role, organisation, user)
        yield


def now():
    return fetch_value('SELECT fn_now()').astimezone(TZ)
