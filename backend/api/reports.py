import datetime as dt

from .database import fetch_value, fetch_one, fetch_all

THRESHOLD = 1.20
REASONS = {'no_forklift': 'No free forklift', 'documents': 'Waiting for documents',
           'forklift_breakdown': 'Forklift breakdown', 'no_space': 'No space in buffer zone'}
RECOMMENDATIONS = {
    'no_forklift': 'Move one forklift to the {} shift. The delay comes from missing equipment, not from the pace of work.',
    'documents': 'Ask carriers for documents before arrival; check the office staffing on the {} shift.',
    'forklift_breakdown': 'Service the forklifts used on the {} shift.',
    'no_space': 'Clear the buffer zone before the {} shift starts.',
}


def month(text):
    if text:
        return dt.date.fromisoformat(f'{text}-01')
    return fetch_value("SELECT max(month) FROM team_coefficients WHERE operation_count >= 30")


def next_month(d):
    return (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)


def indicators(start, end):
    w = fetch_one('SELECT * FROM fn_indicators(%s, %s)', [start, end])
    return {'bookings': w['bookings'], 'no_show': w['no_show'], 'operations': w['operations'], 'stay': w['stay'],
            'waiting': w['waiting'], 'preparation': w['preparation'], 'handling': w['operation'],
            'closing': w['closing'], 'peak': w['peak'],
            'no_show_rate': round(100 * w['no_show'] / w['bookings'], 1) if w['bookings'] else 0}


def teams(start):
    result = fetch_all("""SELECT team, operations, coefficient,
                                 avg_prep_minutes AS preparation, min_per_pallet AS per_pallet,
                                 afternoon_delay_pct AS afternoon_share, main_reason AS reason
                            FROM v_team_report WHERE month = %s ORDER BY team""", [start])
    for w in result:
        code, _, share = (w['reason'] or '').partition(' ')
        w['reason_code'], w['reason'] = code or None, REASONS.get(code, code)
        w['reason_share'] = int(share.strip('(%)')) if share else None
        w['flagged'] = float(w['coefficient']) > THRESHOLD
    return result


def findings(team_rows):
    result = []
    others = [z for z in team_rows if not z['flagged']]
    for z in team_rows:
        if not z['flagged'] or not others:
            continue
        shift = 'afternoon' if (z['afternoon_share'] or 0) >= 50 else 'morning'
        result.append({
            'team': z['team'], 'slower': round((float(z['coefficient']) - 1) * 100),
            'preparation': z['preparation'], 'per_pallet': z['per_pallet'],
            'expected_preparation': round(sum(float(x['preparation']) for x in others) / len(others), 1),
            'expected_per_pallet': round(sum(float(x['per_pallet']) for x in others) / len(others), 2),
            'afternoon_share': z['afternoon_share'], 'reason': z['reason'], 'reason_share': z['reason_share'],
            'recommendation': RECOMMENDATIONS.get(z['reason_code'], 'Review the {} shift.').format(shift)})
    return result


def carriers(start, end):
    return fetch_all("""SELECT o.name AS carrier, o.country_code AS country, count(*) AS bookings,
                               count(*) FILTER (WHERE a.status = 'no_show') AS no_show,
                               round(avg(w.stay_minutes)::numeric, 0) AS stay,
                               round(100.0 * count(*) FILTER (WHERE w.entry > a.slot_start + interval '30 minutes')
                                     / nullif(count(w.entry), 0), 0) AS late_share
                          FROM bookings a JOIN organisations o ON o.id = a.carrier_id
                          LEFT JOIN v_visits w ON w.booking_id = a.id
                         WHERE a.slot_start >= %s AND a.slot_start < %s
                         GROUP BY o.id ORDER BY no_show DESC, late_share DESC NULLS LAST""", [start, end])


def report(start):
    end = next_month(start)
    previous = (start - dt.timedelta(days=1)).replace(day=1)
    team_rows = teams(start)
    return {'month': start, 'kpi': indicators(start, end), 'previous': indicators(previous, start), 'teams': team_rows,
            'threshold': THRESHOLD, 'findings': findings(team_rows),
            'reasons': [{**r, 'name': REASONS.get(r['code'], r['code'])} for r in fetch_all(
                """SELECT p.reason_code AS code, count(*) AS count,
                          round(sum(extract(epoch FROM p.until - p.since)) / 3600) AS hours
                     FROM downtimes p WHERE p.since >= %s AND p.since < %s GROUP BY 1 ORDER BY 2 DESC""", [start, end])]}


def model():
    return {
        'goods': fetch_all("""SELECT t.name AS goods, m.direction, m.pallet_type,
                                     m.min_per_pallet AS per_pallet, m.sample_count AS measurements,
                                     t.default_min_per_pallet AS initial, m.recalculated_at AS updated
                                FROM time_model m JOIN goods t ON t.id = m.goods_id ORDER BY m.min_per_pallet"""),
        'documents': fetch_all("""SELECT k.code AS country, k.name, d.doc_minutes AS minutes,
                                         d.sample_count AS measurements, k.default_doc_minutes AS initial
                                    FROM document_model d JOIN countries k ON k.code = d.country_code ORDER BY d.doc_minutes""")}
