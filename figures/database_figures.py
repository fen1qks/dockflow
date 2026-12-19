import pathlib
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Rectangle

OUT = pathlib.Path(__file__).resolve().parent
INK, MUTED, ACC, SOFT = '#1b2129', '#5a6571', '#f6d58a', '#eef0f2'
GROUPS = {'org': '#dce6f2', 'carrier': '#e4efe0', 'process': '#f6d58a', 'analysis': '#ece1f2'}


def arrow(ax, pts, lab=None, lpos=None, fs=10):
    xs, ys = zip(*pts)
    ax.plot(xs, ys, color=INK, lw=1.4, zorder=1)
    if lab:
        ax.text(*lpos, lab, fontsize=fs, color=MUTED, ha='center', va='center', zorder=6,
                bbox=dict(fc='white', ec='none', pad=1))


def conceptual():
    import math
    fig, ax = plt.subplots(figsize=(17.6, 10.4), dpi=150)
    ax.set_xlim(0, 1760); ax.set_ylim(1040, 0); ax.axis('off')
    X = {0: 160, 1: 520, 2: 880, 3: 1240, 4: 1600}
    E = {
        'Organisation': (1, 90, 'org'), 'Vehicle': (2, 90, 'carrier'), 'Driver': (3, 90, 'carrier'),
        'Centre': (1, 290, 'org'), 'Cargo line': (3, 290, 'process'), 'Goods': (4, 290, 'org'),
        'Dock': (1, 490, 'org'), 'Booking': (2, 490, 'process'), 'Penalty': (3, 490, 'process'),
        'Time model': (4, 490, 'analysis'), 'Team': (0, 690, 'org'), 'Camera': (1, 690, 'org'),
        'Dock operation': (3, 690, 'process'), 'Worker': (0, 890, 'org'),
        'Camera event': (2, 890, 'process'), 'Downtime': (3, 890, 'process'),
    }
    E = {k: (X[c], y, g) for k, (c, y, g) in E.items()}
    W, H = 240, 64

    def clip(x, y, dx, dy):
        t = min(W / 2 / abs(dx) if dx else 1e9, H / 2 / abs(dy) if dy else 1e9)
        return x + dx * t, y + dy * t

    def cardinality(x, y, ux, uy, k):
        px, py = -uy, ux
        ax.text(x + ux * 20 + px * 13, y + uy * 20 + py * 13, k, fontsize=10.5, fontweight='bold', color=INK,
                ha='center', va='center', zorder=6)

    rel = [('Organisation', 'Centre', 'runs', '1', 'N'), ('Organisation', 'Vehicle', 'owns', '1', 'N'),
           ('Centre', 'Dock', 'has', '1', 'N'), ('Centre', 'Team', 'employs', '1', 'N'),
           ('Dock', 'Camera', 'watches', '1', '0..1'), ('Dock', 'Booking', 'assigned', '1', 'N'),
           ('Team', 'Worker', 'members', 'N', 'M'), ('Team', 'Dock', 'schedule', 'N', 'M'),
           ('Vehicle', 'Booking', 'makes', '1', 'N'), ('Driver', 'Booking', 'drives', '1', 'N'),
           ('Organisation', 'Booking', 'books', '1', 'N'), ('Booking', 'Cargo line', 'contains', '1', 'N'),
           ('Cargo line', 'Goods', 'refers to', 'N', '1'), ('Goods', 'Time model', 'has', '1', 'N'),
           ('Booking', 'Penalty', 'charges', '1', 'N'), ('Booking', 'Dock operation', 'handling', '1', '0..1'),
           ('Dock operation', 'Downtime', 'has', '1', 'N'), ('Camera', 'Camera event', 'records', '1', 'N'),
           ('Booking', 'Camera event', 'refers to', '1', 'N')]
    for a, b, lab, ka, kb in rel:
        (x1, y1, _), (x2, y2, _) = E[a], E[b]
        p1 = clip(x1, y1, x2 - x1, y2 - y1); p2 = clip(x2, y2, x1 - x2, y1 - y2)
        arrow(ax, [p1, p2], lab, ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2))
        d = math.hypot(p2[0] - p1[0], p2[1] - p1[1]); ux, uy = (p2[0] - p1[0]) / d, (p2[1] - p1[1]) / d
        cardinality(*p1, ux, uy, ka); cardinality(*p2, -ux, -uy, kb)
    arrow(ax, [(520, 58), (520, 28), (1240, 28), (1240, 58)], 'employs', (880, 28))
    ax.text(532, 46, '1', fontsize=10.5, fontweight='bold'); ax.text(1250, 46, 'N', fontsize=10.5, fontweight='bold')
    arrow(ax, [(280, 700), (310, 700), (310, 965), (1390, 965), (1390, 700), (1360, 700)], 'performs', (850, 965))
    ax.text(292, 688, '1', fontsize=10.5, fontweight='bold'); ax.text(1368, 688, 'N', fontsize=10.5, fontweight='bold')
    for n, (x, y, g) in E.items():
        ax.add_patch(FancyBboxPatch((x - W / 2, y - H / 2), W, H, boxstyle='round,pad=0,rounding_size=8',
                                    fc=GROUPS[g], ec=INK, lw=1.6, zorder=3))
        ax.text(x, y, n, ha='center', va='center', fontsize=12.5, fontweight='bold', color=INK, zorder=4)
    for i, (g, t) in enumerate([('org', 'organisation, resources'), ('carrier', 'carrier'),
                                ('process', 'handling process'), ('analysis', 'analysis results')]):
        ax.add_patch(Rectangle((40 + i * 280, 1005), 26, 18, fc=GROUPS[g], ec=INK))
        ax.text(74 + i * 280, 1014, t, va='center', fontsize=11, color=INK)
    fig.savefig(OUT / 'fig4_conceptual.png', bbox_inches='tight', facecolor='white'); plt.close(fig)


def erd():
    T = {
        'centres': (40, 60, 'org', ['PK id', 'FK organisation_id', 'name', 'opens_at', 'closes_at', 'buffer_percent']),
        'docks': (40, 340, 'org', ['PK id', 'FK centre_id', 'number', 'cold', 'active']),
        'cameras': (40, 560, 'org', ['PK id', 'FK centre_id', 'FK dock_id', 'kind', 'api_key_hash']),
        'team_schedule': (40, 780, 'org', ['PK FK dock_id', 'PK work_date', 'PK shift', 'FK team_id']),
        'workers': (40, 1100, 'org', ['PK id', 'FK centre_id', 'first_name', 'last_name']),
        'organisations': (440, 60, 'org', ['PK id', 'name', 'U tax_id', 'FK country_code', 'kind']),
        'vehicles': (440, 230, 'carrier', ['PK id', 'FK carrier_id', 'U plate', 'cold']),
        'drivers': (440, 380, 'carrier', ['PK id', 'FK carrier_id', 'full_name', 'phone']),
        'camera_events': (440, 620, 'process', ['PK id', 'FK camera_id', 'FK booking_id', 'kind', 'plate_read',
                                               'confidence', 'event_time']),
        'teams': (440, 900, 'org', ['PK id', 'FK centre_id', 'name']),
        'team_members': (440, 1080, 'org', ['PK FK team_id', 'PK FK worker_id', 'PK since', 'until']),
        'bookings': (840, 230, 'process', ['PK id', 'U number', 'FK centre_id', 'FK carrier_id', 'FK vehicle_id',
                                        'FK driver_id', 'FK dock_id', 'direction', 'slot_start', 'slot_end',
                                        'planned_minutes', 'status']),
        'dock_operations': (840, 650, 'process', ['PK id', 'FK U booking_id', 'FK team_id', 'start', 'finish',
                                                'pallets_handled', 'damages', 'breakdown']),
        'downtimes': (840, 940, 'process', ['PK id', 'FK operation_id', 'FK reason_code', 'since', 'until']),
        'cargo_lines': (1240, 60, 'process', ['PK id', 'FK booking_id', 'FK goods_id', 'FK pallet_type', 'pallet_count']),
        'goods': (1240, 260, 'org', ['PK id', 'U name', 'cold', 'default_min_per_pallet']),
        'time_model': (1240, 430, 'analysis', ['PK FK goods_id', 'PK direction', 'PK FK pallet_type', 'min_per_pallet',
                                          'sample_count']),
        'penalties': (1240, 630, 'process', ['PK id', 'FK booking_id', 'kind', 'charged_at', 'status']),
    }
    W, HH, RH = 320, 30, 21
    fig, ax = plt.subplots(figsize=(16, 12.6), dpi=150)
    ax.set_xlim(0, 1600); ax.set_ylim(1260, 0); ax.axis('off')

    def h(t):
        return HH + RH * len(T[t][3]) + 6

    def anchor(t, side, frac=0.5):
        x, y = T[t][0], T[t][1]
        return {'l': (x, y + h(t) * frac), 'r': (x + W, y + h(t) * frac),
                't': (x + W * frac, y), 'b': (x + W * frac, y + h(t))}[side]

    lines = [
        [anchor('organisations', 'l', .4), anchor('centres', 'r', .3)],
        [anchor('organisations', 'b', .5), anchor('vehicles', 't', .5)],
        [anchor('organisations', 'l', .8), (425, anchor('organisations', 'l', .8)[1]), (425, anchor('drivers', 'l', .5)[1]), anchor('drivers', 'l', .5)],
        [anchor('organisations', 'r', .5), (800, anchor('organisations', 'r', .5)[1]), (800, anchor('bookings', 'l', .15)[1]), anchor('bookings', 'l', .15)],
        [anchor('centres', 't', .5), (200, 30), (1000, 30), anchor('bookings', 't', .5)],
        [anchor('centres', 'b', .5), anchor('docks', 't', .5)],
        [anchor('docks', 'b', .5), anchor('cameras', 't', .5)],
        [anchor('cameras', 'l', .3), (22, anchor('cameras', 'l', .3)[1]), (22, anchor('centres', 'l', .5)[1]), anchor('centres', 'l', .5)],
        [anchor('docks', 'l', .6), (12, anchor('docks', 'l', .6)[1]), (12, anchor('team_schedule', 'l', .3)[1]), anchor('team_schedule', 'l', .3)],
        [anchor('docks', 'r', .5), (400, anchor('docks', 'r', .5)[1]), (400, 560), (820, 560), (820, anchor('bookings', 'l', .82)[1]), anchor('bookings', 'l', .82)],
        [anchor('vehicles', 'r', .5), (800, anchor('vehicles', 'r', .5)[1]), (800, anchor('bookings', 'l', .3)[1]), anchor('bookings', 'l', .3)],
        [anchor('drivers', 'r', .5), (810, anchor('drivers', 'r', .5)[1]), (810, anchor('bookings', 'l', .5)[1]), anchor('bookings', 'l', .5)],
        [anchor('bookings', 'r', .1), (1210, anchor('bookings', 'r', .1)[1]), (1210, anchor('cargo_lines', 'l', .5)[1]), anchor('cargo_lines', 'l', .5)],
        [anchor('cargo_lines', 'b', .5), anchor('goods', 't', .5)],
        [anchor('goods', 'b', .5), anchor('time_model', 't', .5)],
        [anchor('bookings', 'r', .85), (1210, anchor('bookings', 'r', .85)[1]), (1210, anchor('penalties', 'l', .4)[1]), anchor('penalties', 'l', .4)],
        [anchor('bookings', 'b', .5), anchor('dock_operations', 't', .5)],
        [anchor('bookings', 'b', .15), (888, 600), (790, 600), (790, anchor('camera_events', 'r', .25)[1]), anchor('camera_events', 'r', .25)],
        [anchor('cameras', 'r', .5), (400, anchor('cameras', 'r', .5)[1]), (400, anchor('camera_events', 'l', .3)[1]), anchor('camera_events', 'l', .3)],
        [anchor('dock_operations', 'b', .5), anchor('downtimes', 't', .5)],
        [anchor('dock_operations', 'l', .6), (800, anchor('dock_operations', 'l', .6)[1]), (800, anchor('teams', 'r', .5)[1]), anchor('teams', 'r', .5)],
        [anchor('team_schedule', 'r', .7), (400, anchor('team_schedule', 'r', .7)[1]), (400, anchor('teams', 'l', .4)[1]), anchor('teams', 'l', .4)],
        [anchor('teams', 'b', .5), anchor('team_members', 't', .5)],
        [anchor('team_members', 'l', .5), anchor('workers', 'r', .5)],
    ]
    for pts in lines:
        xs, ys = zip(*pts)
        ax.plot(xs, ys, color=INK, lw=1.2, zorder=1)
    for t, (x, y, g, cols) in T.items():
        ax.add_patch(Rectangle((x, y), W, h(t), fc='white', ec=INK, lw=1.4, zorder=3))
        ax.add_patch(Rectangle((x, y), W, HH, fc=GROUPS[g], ec=INK, lw=1.4, zorder=3))
        ax.text(x + 10, y + HH / 2, t, va='center', fontsize=12, fontweight='bold', color=INK, zorder=4,
                family='DejaVu Sans Mono')
        for i, c in enumerate(cols):
            parts = c.split(' ')
            key = ' '.join(p for p in parts if p in ('PK', 'FK', 'U'))
            name = parts[-1]
            yy = y + HH + 4 + RH * i + RH / 2
            ax.text(x + 10, yy, key, va='center', fontsize=9, color=MUTED, fontweight='bold', zorder=4)
            ax.text(x + 72, yy, name, va='center', fontsize=10.5, color=INK, zorder=4, family='DejaVu Sans Mono',
                    fontweight='bold' if 'PK' in key else 'normal')
    ax.text(1240, 900, 'Other tables (dictionaries, history, analysis):', fontsize=10.5, fontweight='bold', color=INK)
    rest = ['countries, pallet_types, downtime_reasons,', 'hourly_limits, users,', 'status_history, delay_reports,',
            'document_model, team_coefficients,', 'audit_log']
    for i, r in enumerate(rest):
        ax.text(1240, 930 + i * 24, r, fontsize=10.5, color=INK, family='DejaVu Sans Mono')
    ax.text(1240, 1080, 'PK – primary key, FK – foreign key,\nU – unique value', fontsize=10, color=MUTED)
    fig.savefig(OUT / 'fig5_erd.png', bbox_inches='tight', facecolor='white'); plt.close(fig)


def sequence():
    fig, ax = plt.subplots(figsize=(16, 8.0), dpi=150)
    ax.set_xlim(0, 1600); ax.set_ylim(800, 0); ax.axis('off')
    U = [('Gate camera', 120), ('Django REST API', 440), ('PostgreSQL\n(triggers, logic)', 800),
         ('Dispatcher panel\n(React)', 1160), ('Driver\n(phone)', 1480)]
    for n, x in U:
        ax.add_patch(FancyBboxPatch((x - 120, 20), 240, 64, boxstyle='round,pad=0,rounding_size=8',
                                    fc=ACC if 'PostgreSQL' in n else SOFT, ec=INK, lw=1.6))
        ax.text(x, 52, n, ha='center', va='center', fontsize=12, fontweight='bold', color=INK)
        ax.plot([x, x], [84, 790], color=MUTED, lw=1.2, ls='--', zorder=0)
    msgs = [(120, 440, 'POST /api/camera-events {entry, DW 4KX21, 08:00} + API key'),
            (440, 800, 'INSERT INTO camera_events'),
            (800, 800, 'trg_event_assign: booking matched by plate'),
            (800, 800, 'trg_event_process: status “at_gate”'),
            (800, 800, 'fn_assign_dock: T × coefficient × 1.3; smallest gap → R5'),
            (800, 800, 'trg_status_history, trg_audit'),
            (800, 440, 'result: booking WRO/2026/…, dock R5, slot 08:00–09:22'),
            (440, 1480, 'notification: “Go to dock R5”'),
            (440, 1160, 'yard and dock state update'),
            (440, 120, '201 Created')]
    y = 130
    for a, b, t in msgs:
        if a == b:
            ax.add_patch(Rectangle((a - 8, y - 14), 16, 50, fc=ACC, ec=INK, lw=1, zorder=2))
            ax.annotate('', xy=(a + 8, y + 22), xytext=(a + 60, y + 22),
                        arrowprops=dict(arrowstyle='-|>', color=INK, lw=1.3, connectionstyle='arc3,rad=0'))
            ax.plot([a + 8, a + 60, a + 60], [y - 2, y - 2, y + 22], color=INK, lw=1.3)
            ax.text(a + 72, y + 10, t, va='center', fontsize=11, color=INK, bbox=dict(fc='white', ec='none', pad=1))
            y += 66
        else:
            ls = '--' if t.startswith(('result', '201')) else '-'
            ax.annotate('', xy=(b, y), xytext=(a, y),
                        arrowprops=dict(arrowstyle='-|>', color=INK, lw=1.4, ls=ls))
            ax.text((a + b) / 2, y - 12, t, ha='center', fontsize=11, color=INK,
                    bbox=dict(fc='white', ec='none', pad=1))
            y += 62
    fig.savefig(OUT / 'fig6_sequence.png', bbox_inches='tight', facecolor='white'); plt.close(fig)


if __name__ == '__main__':
    conceptual(); erd(); sequence()
    print('ok')
