import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'tests')]
from local_pg import copy_database
from playwright.sync_api import expect, sync_playwright

DATABASE, PORT = 'dockflow_e2e', 8001
URL = f'http://localhost:{PORT}'
SCREENSHOTS = ROOT / 'docs' / 'screenshots'
RESULTS, TESTS, ERRORS = [], [], []


def test(name):
    def decorate(f):
        TESTS.append((name, f))
        return f
    return decorate


class RoleSession:
    def __init__(self, browser, role, width=1440, height=900):
        self.k = browser.new_context(viewport={'width': width, 'height': height}, device_scale_factor=2, locale='en-GB',
                                     timezone_id='Europe/Warsaw', accept_downloads=True)
        self.k.set_default_timeout(15000)
        self.s = self.k.new_page()
        self.s.on('pageerror', lambda e: ERRORS.append(f'{role}: {e}'))
        self.s.on('response', lambda r: ERRORS.append(f'{role}: {r.status} {r.url}') if r.status >= 500 else None)
        self.s.goto(URL)
        self.s.locator('.accounts button', has_text=role).first.click()
        self.s.wait_for_selector('.app')

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.k.close()

    def open_page(self, page):
        self.s.goto(f'{URL}/#/{page}')
        self.ready()

    def ready(self):
        self.s.wait_for_load_state('networkidle')
        expect(self.s.get_by_text('Loading…')).to_have_count(0, timeout=15000)
        self.s.wait_for_timeout(250)

    def screenshot(self, name):
        self.ready()
        self.s.mouse.move(0, 0)
        self.s.screenshot(path=SCREENSHOTS / f'{name}.png')

    def advance(self, button, times=1):
        for _ in range(times):
            with self.s.expect_response(lambda r: 'demo/clock' in r.url, timeout=60000):
                self.s.locator('.demo button', has_text=button).first.click()
        self.ready()


@test('A carrier books a slot and sees it on the list')
def t1(b):
    with RoleSession(b, 'Carrier') as r:
        r.open_page('book')
        r.s.locator('.slot').first.wait_for()
        r.s.locator('.slot:not([disabled])').nth(2).click()
        r.screenshot('booking')
        r.s.locator('button.primary').click()
        number = r.s.locator('.confirmed h2').inner_text().replace('Booked: ', '')
        r.screenshot('booking_confirmed')
        r.open_page('bookings')
        expect(r.s.get_by_text(number)).to_be_visible()
        r.screenshot('my_bookings')
        return number


@test('Slot length changes with the number of pallets')
def t2(b):
    with RoleSession(b, 'Carrier') as r:
        r.open_page('book')
        count = {}
        for n in (10, 33):
            with r.s.expect_response(lambda x: '/api/slots/' in x.url):
                r.s.get_by_label('Pallets').fill(str(n))
            r.s.wait_for_timeout(300)
            count[n] = r.s.locator('.estimate b').last.inner_text()
        assert count[10] != count[33]
        return ', '.join(f'{n} pallets {v}' for n, v in count.items())


@test('A carrier reports a delay, the slot moves')
def t3(b):
    with RoleSession(b, 'Carrier') as r:
        r.open_page('delay')
        r.s.locator('.delay button').click()
        result = r.s.locator('.delay .success').inner_text()
        r.screenshot('delay')
        assert 'No penalty' in result
        return result


@test('A driver sees the dock and the time on a phone')
def t7(b):
    with RoleSession(b, 'Driver', 390, 844) as r:
        r.s.locator('.dock-large').wait_for()
        dock = r.s.locator('.dock-large').inner_text()
        assert not r.s.evaluate('document.documentElement.scrollWidth > innerWidth + 1')
        r.screenshot('driver')
        return f'dock {dock}, no horizontal scrolling'


@test('Gate: a known vehicle gets a dock, an unknown one raises an alert')
def t4(b):
    with RoleSession(b, 'Gate security') as r:
        r.ready()
        r.s.get_by_label('Plate').fill('XY 99999')
        r.s.get_by_role('button', name='Confirm entry').click()
        expect(r.s.get_by_text('no booking found')).to_be_visible()
        r.s.get_by_role('button', name='Entry', exact=True).nth(2).click()
        expect(r.s.locator('.result.green')).to_be_visible()
        result = r.s.locator('.result').inner_text().replace('\n', ', ')
        r.screenshot('gate')
        return result


@test('Tablet: START, downtime, STOP and team statistics')
def t5(b):
    with RoleSession(b, 'Team leader') as r:
        r.s.locator('.demo select').select_option('R3')
        r.s.locator('.tablet .heading select').select_option('R3')
        for _ in range(60):
            start = r.s.locator('button.start')
            if start.count() and start.is_enabled():
                break
            r.advance('+1 min')
        r.s.locator('button.start').click()
        expect(r.s.locator('button.stop')).to_be_enabled()
        r.advance('+15', 2)
        r.s.get_by_role('button', name='No free forklift').click()
        expect(r.s.get_by_text('Saved: No free forklift')).to_be_visible()
        r.screenshot('tablet')
        r.s.locator('button.stop').click()
        result = r.s.locator('.success').inner_text()
        r.open_page('teams')
        assert 'finished' in result
        return result


@test('Dispatcher: the yard after a few hours, manual dock change')
def t6(b):
    with RoleSession(b, 'Dispatcher') as r:
        r.s.locator('.demo select').select_option('')
        r.advance('+60', 4)
        for _ in range(24):
            if r.s.locator('.waiting').count() >= 2 and r.s.locator('.dock.red').count():
                break
            r.advance('+15')
        assert r.s.locator('.dock').count() == 12
        r.screenshot('yard')
        clock = r.s.locator('.demo b').inner_text()
        if r.s.locator('.waiting').count():
            r.s.locator('.waiting').first.click()
            r.s.get_by_role('dialog').wait_for()
            r.screenshot('dock_change')
            r.s.get_by_role('button', name='Close').click()
        for x in ('waiting', 'bookings', 'alerts'):
            r.open_page(x)
            r.screenshot(f'dispatcher_{x}')
        return f'12 docks, {clock}'


@test('Manager: the report points to team B, the PDF downloads')
def t8(b):
    with RoleSession(b, 'Manager') as r:
        r.screenshot('dashboard')
        r.open_page('monthly')
        expect(r.s.get_by_text('Team B: why 42% slower?')).to_be_visible()
        r.screenshot('report')
        with r.s.expect_download() as d:
            r.s.get_by_role('button', name='Download PDF').click()
        d.value.save_as(ROOT / 'docs' / 'report_september_2026.pdf')
        for x in ('teams', 'carriers', 'model'):
            r.open_page(x)
            r.screenshot(f'manager_{x}')
        return f'Team B 42%, {d.value.suggested_filename}'


@test('Administrator: CSV import and camera list')
def t9(b):
    with RoleSession(b, 'Administrator') as r:
        r.screenshot('admin_centre')
        for x in ('cameras', 'shifts', 'users', 'audit'):
            r.open_page(x)
            r.screenshot(f'admin_{x}')
        r.open_page('dictionaries')
        r.s.locator('input[type=file]').set_input_files(str(ROOT / 'data' / 'history_sample.csv'))
        result = r.s.locator('.success').inner_text()
        r.screenshot('admin_import')
        return result


@test('All screens open without errors, also on a phone')
def t10(b):
    count = 0
    for role in ('Carrier', 'Driver', 'Dispatcher', 'Gate security', 'Team leader', 'Manager', 'Administrator'):
        with RoleSession(b, role, 390, 844) as r:
            for h in r.s.eval_on_selector_all('nav a', 'a => a.map(x => x.hash.slice(2))') or ['']:
                r.open_page(h)
                assert not r.s.evaluate('document.documentElement.scrollWidth > innerWidth + 1'), f'{role}/{h}'
                count += 1
    assert not ERRORS, ERRORS
    return f'{count} screens, 0 errors'


def main():
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    copy_database('dockflow_template', DATABASE)
    server = subprocess.Popen([sys.executable, ROOT / 'start.py', '--no-browser'], stdout=subprocess.DEVNULL,
                              env={**os.environ, 'PORT': str(PORT), 'DOCKFLOW_DATABASE': DATABASE})
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(URL, timeout=1)
                break
            except OSError:
                time.sleep(.5)
        with sync_playwright() as p:
            b = p.chromium.launch(channel='chrome')
            s = b.new_page(viewport={'width': 1440, 'height': 900}, device_scale_factor=2)
            s.goto(URL)
            s.wait_for_selector('.accounts')
            s.screenshot(path=SCREENSHOTS / 'login.png')
            for name, f in TESTS:
                t0 = time.perf_counter()
                try:
                    result, ok = f(b), True
                except Exception as e:
                    result, ok = f'ERROR: {type(e).__name__} {str(e)[:300]}', False
                RESULTS.append({'test': name, 'result': result, 'ok': ok, 's': round(time.perf_counter() - t0, 1)})
                print('✓' if ok else '✗', name, '–', result, flush=True)
            b.close()
    finally:
        server.terminate()
        server.wait()
    n = sum(w['ok'] for w in RESULTS)
    print(f'\n{n}/{len(RESULTS)} E2E tests passed')
    (ROOT / 'tests' / 'e2e_results.json').write_text(json.dumps(RESULTS, ensure_ascii=False, indent=1), encoding='utf-8')
    sys.exit(n != len(RESULTS))


if __name__ == '__main__':
    main()
