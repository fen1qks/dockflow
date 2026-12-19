import os
import pathlib
import re

import psycopg2

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA_DIR = pathlib.Path(os.environ.get('DOCKFLOW_PGDATA', ROOT / '.pgdata'))
_server = None


def dsn(database='postgres'):
    global _server
    if os.environ.get('DOCKFLOW_DSN'):
        return re.sub(r'/[^/?]*(\?|$)', rf'/{database}\1', os.environ['DOCKFLOW_DSN'], count=0)
    if _server is None:
        import pgserver
        DATA_DIR.mkdir(exist_ok=True)
        _server = pgserver.get_server(str(DATA_DIR), cleanup_mode='stop')
    return _server.get_uri(database=database)


def connect(new_database=False, database='postgres'):
    con = psycopg2.connect(dsn(database))
    con.autocommit = True
    if new_database:
        cur = con.cursor()
        for file in sorted((ROOT / 'db').glob('0*.sql')):
            cur.execute(file.read_text(encoding='utf-8'))
            print('loaded',file.name)
    con.cursor().execute('SET search_path = dockflow')
    return con


def copy_database(template, target):
    con = psycopg2.connect(dsn('template1'))
    con.autocommit = True
    cur = con.cursor()
    cur.execute(f'DROP DATABASE IF EXISTS {target} WITH (FORCE)')
    cur.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()", (template,))
    cur.execute(f'CREATE DATABASE {target} TEMPLATE {template}')
    con.close()


def database_exists(name):
    con = psycopg2.connect(dsn('template1'))
    cur = con.cursor()
    cur.execute('SELECT 1 FROM pg_database WHERE datname = %s', (name,))
    exists = cur.fetchone() is not None
    con.close()
    return exists


if __name__ == '__main__':
    connect(new_database=True)
