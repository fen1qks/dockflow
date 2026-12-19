import os
import pathlib
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import venv
import webbrowser

ROOT = pathlib.Path(__file__).resolve().parent
VENV = ROOT / '.venv'
PYTHON = VENV / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
PORT = int(os.environ.get('PORT', 8000))
URL = f'http://localhost:{PORT}'


def ensure_environment():
    if os.environ.get('DOCKFLOW_DSN'):
        return
    if not PYTHON.exists():
        if sys.version_info[:2] != (3, 12):
            sys.exit('Python 3.12 is required: run "python3.12 start.py"')
        print('Creating the environment and installing libraries (first run only)…')
        venv.create(VENV, with_pip=True)
        subprocess.check_call([PYTHON, '-m', 'pip', 'install', '-q', '-r', ROOT / 'requirements-local.txt'])
    if pathlib.Path(sys.prefix).resolve() != VENV.resolve():
        os.execv(PYTHON, [str(PYTHON), str(ROOT / 'start.py'), *sys.argv[1:]])


def open_page():
    for _ in range(100):
        try:
            urllib.request.urlopen(URL, timeout=1)
            webbrowser.open(URL)
            return
        except OSError:
            time.sleep(.2)


def main():
    ensure_environment()
    sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'simulator'), str(ROOT / 'backend')]
    from local_pg import dsn, database_exists
    dsn()
    if not database_exists('dockflow_template') or not database_exists('dockflow') or '--reset' in sys.argv:
        print('Preparing data: 3 months of operation and the demo day…')
        subprocess.check_call([sys.executable, ROOT / 'simulator' / 'generate_history.py'])
        subprocess.check_call([sys.executable, ROOT / 'simulator' / 'prepare_demo.py', '--reset'])
    jobs = subprocess.Popen([sys.executable, ROOT / 'backend' / 'manage.py', 'jobs'])
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'dockflow.settings')
    from dockflow.wsgi import application
    from waitress import serve
    print(f'\nDockFlow is running: {URL}   (stop: Ctrl+C)\n')
    if '--no-browser' not in sys.argv:
        threading.Thread(target=open_page, daemon=True).start()
    try:
        serve(application, host=os.environ.get('HOST', '127.0.0.1'), port=PORT, threads=8, ident='DockFlow')
    finally:
        jobs.terminate()


if __name__ == '__main__':
    main()
