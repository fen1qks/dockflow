import json, pathlib
from local_pg import connect

con = connect(); cur = con.cursor()


def q(sql):
    cur.execute(sql)
    columns = [d[0] for d in cur.description]
    return [dict(zip(columns, [float(v) if hasattr(v, 'as_integer_ratio') and not isinstance(v, int) else v for v in r]))
            for r in cur.fetchall()]


w = {
    'counts': q("""SELECT (SELECT count(*) FROM bookings) bookings, (SELECT count(*) FROM dock_operations) operations,
                          (SELECT count(*) FROM camera_events) events, (SELECT count(*) FROM downtimes) downtimes,
                          (SELECT count(*) FROM penalties) penalties, (SELECT count(*) FROM vehicles) vehicles,
                          (SELECT count(*) FROM organisations WHERE kind='carrier') carriers""")[0],
    'model': q("""SELECT t.name, m.direction, m.min_per_pallet, m.sample_count FROM time_model m
                  JOIN goods t ON t.id = m.goods_id ORDER BY m.min_per_pallet"""),
    'documents': q("SELECT country_code, doc_minutes, sample_count FROM document_model ORDER BY doc_minutes"),
    'teams': q("""SELECT team, operations, coefficient, avg_prep_minutes, min_per_pallet, afternoon_delay_pct,
                         main_reason FROM v_team_report WHERE month = '2026-09-01' ORDER BY team"""),
    'segments': q("""SELECT round(avg(waiting_minutes)::numeric,0) waiting, round(avg(prep_minutes)::numeric,0) preparation,
                            round(avg(operation_minutes)::numeric,0) operation, round(avg(closing_minutes)::numeric,0) closing,
                            round(avg(stay_minutes)::numeric,0) stay FROM v_visits""")[0],
}
pathlib.Path(__file__).with_name('analysis_results.json').write_text(json.dumps(w, ensure_ascii=False, indent=1, default=str))
print(json.dumps(w, ensure_ascii=False, indent=1, default=str))
