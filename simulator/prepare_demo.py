import datetime as dt
import hashlib
import json
import pathlib
import random
import secrets
import sys
import uuid

from argon2 import PasswordHasher

from engine import Engine, demand, book
from generate_history import local

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / 'tests'))
from local_pg import database_exists, copy_database, connect

DAY = dt.date(2026, 10, 6)
COMPANY_NAMES = {
    'PL': (['Odra', 'Ślęza', 'Karkonosz', 'Baryczka', 'Sudety', 'Bystrzyca', 'Widawa', 'Piast', 'Kaczawa'],
           ['Trans', 'Cargo', 'Spedycja', 'Logistyka']),
    'DE': (['Elbtal', 'Lausitz', 'Nordhafen', 'Rheinbogen'], ['Spedition', 'Logistik']),
    'UA': (['Dnister', 'Karpaty', 'Polissia', 'Halych'], ['Trans', 'Avto']),
    'CZ': (['Morava', 'Vltava', 'Krkonoše'], ['Transport', 'Kargo']),
    'LT': (['Neris', 'Baltija'], ['Trans', 'Logistika']),
    'RO': (['Carpat', 'Mureș'], ['Trans', 'Cargo']),
    'NL': (['Waal', 'Polder', 'Zeeland'], ['Transport', 'Vracht']),
}
PEOPLE = {
    'PL': (['Adam', 'Piotr', 'Marek', 'Tomasz', 'Paweł', 'Jan', 'Rafał', 'Grzegorz'], ['Nowicki', 'Zając', 'Wrona', 'Maj', 'Sikora', 'Bąk', 'Lis']),
    'DE': (['Jürgen', 'Stefan', 'Uwe', 'Lars'], ['Schulz', 'Krause', 'Vogel', 'Lange', 'Braun']),
    'UA': (['Andrii', 'Taras', 'Ihor', 'Petro'], ['Melnyk', 'Bondar', 'Koval', 'Savchuk', 'Lysenko']),
    'CZ': (['Jiří', 'Pavel', 'Martin', 'Petr'], ['Dvořák', 'Veselý', 'Novák', 'Beneš']),
    'LT': (['Jonas', 'Tomas', 'Mantas'], ['Petrauskas', 'Urbonas', 'Balčiūnas']),
    'RO': (['Ion', 'Mihai', 'Radu'], ['Popa', 'Munteanu', 'Stan', 'Dobre']),
    'NL': (['Jan', 'Pieter', 'Bram'], ['de Vries', 'Bakker', 'Visser']),
}

PHONE_PREFIXES = {'PL': '+48', 'DE': '+49', 'UA': '+380', 'CZ': '+420', 'LT': '+370', 'RO': '+40', 'NL': '+31'}


def rename(cur):
    cur.execute("SELECT id, country_code, row_number() OVER (PARTITION BY country_code ORDER BY id) - 1 FROM organisations WHERE kind = 'carrier'")
    for org_id_, country, n in cur.fetchall():
        a, b = COMPANY_NAMES[country]
        cur.execute('UPDATE organisations SET name = %s WHERE id = %s', (f'{a[n % len(a)]} {b[n // len(a) % len(b)]}', org_id_))
    cur.execute('SELECT k.id, o.country_code FROM drivers k JOIN organisations o ON o.id = k.carrier_id')
    for kid, country in cur.fetchall():
        im, nz = PEOPLE[country]
        cur.execute('UPDATE drivers SET full_name = %s, phone = %s WHERE id = %s',
                    (f'{im[kid % len(im)]} {nz[(kid * 3 + kid // len(im)) % len(nz)]}', f'{PHONE_PREFIXES[country]} 500 000 {kid % 1000:03d}', kid))


def accounts(cur):
    demo = json.loads((ROOT / 'demo_accounts.json').read_text(encoding='utf-8'))
    digest = 'argon2' + PasswordHasher(time_cost=2, memory_cost=102400, parallelism=8).hash(demo['password'])
    cur.execute("""SELECT o.id, a.driver_id FROM bookings a JOIN organisations o ON o.id = a.carrier_id
                    WHERE o.country_code = 'PL' AND a.status = 'planned' AND a.slot_start BETWEEN %s AND %s
                    ORDER BY (SELECT count(*) FROM bookings x WHERE x.carrier_id = o.id AND x.slot_start > %s) DESC, a.slot_start
                    LIMIT 1""", (local(DAY, 11 * 60), local(DAY, 18 * 60), local(DAY, 0)))
    company, driver = cur.fetchone()
    for k in demo['accounts']:
        cur.execute('SELECT id FROM users WHERE email = %s', (k['email'],))
        w = cur.fetchone()
        if not w:
            cur.execute('INSERT INTO users (organisation_id, keycloak_id, email, role) VALUES (%s, %s, %s, %s) RETURNING id',
                        (company, str(uuid.uuid4()), k['email'], k['role']))
            w = cur.fetchone()
        cur.execute('INSERT INTO accounts (user_id, driver_id, password_hash) VALUES (%s, %s, %s)',
                    (w[0], driver if k['role'] == 'driver' else None, digest))


def prepare():
    copy_database('postgres', 'dockflow_template')
    con = connect(database='dockflow_template')
    cur = con.cursor()
    rename(cur)
    cur.execute('SELECT id FROM cameras')
    for (kid,) in cur.fetchall():
        cur.execute('UPDATE cameras SET api_key_hash = %s WHERE id = %s',
                    (hashlib.sha256(secrets.token_bytes(32)).hexdigest(), kid))
    cur.execute("SELECT set_config('dockflow.now', %s, false), set_config('dockflow.user', 'portal', false)",
                (local(DAY - dt.timedelta(days=1), 12 * 60).isoformat(),))
    rng = random.Random(2026)
    for offset, level in ((0, .74), (1, .55), (2, .45), (3, .35), (4, .25), (6, .2), (7, .15)):
        for trip in demand(cur, DAY + dt.timedelta(days=offset), rng, level):
            book(cur, trip)
    t = Engine(con).run(local(DAY, 5 * 60), local(DAY, 9 * 60 + 40))
    cur.execute('INSERT INTO settings VALUES (%s, %s)', ('simulation_time', t.isoformat()))
    accounts(cur)
    con.close()
    copy_database('dockflow_template', 'dockflow')


if __name__ == '__main__':
    if not database_exists('dockflow') or '--reset' in sys.argv:
        prepare()
        print('demo database ready')
