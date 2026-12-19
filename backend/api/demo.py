import datetime as dt
import threading

import psycopg2
from django.conf import settings
from django.db import connection

from local_pg import copy_database
from engine import Engine

LOCK = threading.Lock()


def owner_connection():
    con = psycopg2.connect(settings.OWNER_DSN)
    con.autocommit = True
    con.cursor().execute('SET search_path = dockflow')
    return con


def save(cur, key, value):
    cur.execute('INSERT INTO settings VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value',
                (key, value))


def read(cur, key):
    cur.execute('SELECT value FROM settings WHERE key = %s', (key,))
    w = cur.fetchone()
    return w[0] if w else ''


def step(minutes):
    with LOCK:
        con = owner_connection()
        cur = con.cursor()
        t = dt.datetime.fromisoformat(read(cur, 'simulation_time'))
        r = read(cur, 'manual_dock')
        t = Engine(con, {r} if r else ()).run(t, t + dt.timedelta(minutes=minutes))
        save(cur, 'simulation_time', t.isoformat())
        con.close()
        return t


def set_manual_dock(number):
    con = owner_connection()
    save(con.cursor(), 'manual_dock', str(number)[:10])
    con.close()


def reset():
    with LOCK:
        connection.close()
        copy_database('dockflow_template', settings.DATABASE)
        con = owner_connection()
        t = read(con.cursor(), 'simulation_time')
        con.close()
        return t
