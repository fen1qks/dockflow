SET search_path = dockflow;

CREATE SEQUENCE booking_number_seq;

CREATE FUNCTION fn_status_occupies(p_status text) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$ SELECT p_status NOT IN ('waiting_list', 'no_show', 'rejected', 'cancelled') $$;

CREATE FUNCTION fn_now() RETURNS timestamptz
LANGUAGE sql STABLE AS $$
    SELECT coalesce(nullif(current_setting('dockflow.now', true), '')::timestamptz, now())
$$;

CREATE FUNCTION fn_org() RETURNS int
LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('dockflow.org_id', true), '')::int $$;

CREATE FUNCTION fn_check_carrier(p_carrier int) RETURNS void
LANGUAGE plpgsql STABLE AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM organisations o WHERE o.id = fn_org() AND o.kind = 'carrier')
       AND p_carrier IS DISTINCT FROM fn_org() THEN
        RAISE EXCEPTION 'No access to the data of another carrier';
    END IF;
END $$;

CREATE FUNCTION fn_min_per_pallet(p_goods int, p_direction text, p_pallet_type text) RETURNS numeric
LANGUAGE sql STABLE AS $$
    SELECT coalesce(
        (SELECT m.min_per_pallet FROM time_model m
          WHERE m.goods_id = p_goods AND m.direction = p_direction
            AND m.pallet_type = p_pallet_type AND m.sample_count >= 30),
        (SELECT t.default_min_per_pallet FROM goods t WHERE t.id = p_goods))
$$;

CREATE FUNCTION fn_document_minutes(p_country char) RETURNS numeric
LANGUAGE sql STABLE AS $$
    SELECT coalesce(
        (SELECT d.doc_minutes FROM document_model d
          WHERE d.country_code = p_country AND d.sample_count >= 30),
        (SELECT k.default_doc_minutes FROM countries k WHERE k.code = p_country))
$$;

CREATE FUNCTION fn_team_coefficient(p_team int, p_time timestamptz) RETURNS numeric
LANGUAGE sql STABLE AS $$
    SELECT coalesce(
        (SELECT w.coefficient FROM team_coefficients w
          WHERE w.team_id = p_team
            AND w.month < date_trunc('month', p_time AT TIME ZONE 'Europe/Warsaw')
          ORDER BY w.month DESC LIMIT 1),
        1.00)
$$;

CREATE FUNCTION fn_team_at_dock(p_dock int, p_time timestamptz) RETURNS int
LANGUAGE sql STABLE AS $$
    SELECT p.team_id FROM team_schedule p
     WHERE p.dock_id = p_dock
       AND p.work_date = (p_time AT TIME ZONE 'Europe/Warsaw')::date
       AND p.shift = CASE WHEN extract(hour FROM p_time AT TIME ZONE 'Europe/Warsaw') < 14 THEN 1 ELSE 2 END
$$;

CREATE FUNCTION fn_minutes_for_lines(p_country char, p_direction text, p_lines jsonb, p_coefficient numeric DEFAULT 1)
RETURNS numeric LANGUAGE sql STABLE AS $$
    SELECT (fn_document_minutes(p_country)
            + coalesce(sum((x->>'pallet_count')::int
                 * fn_min_per_pallet((x->>'goods_id')::int, p_direction, x->>'pallet_type')), 0)) * p_coefficient
      FROM jsonb_array_elements(p_lines) x
$$;

CREATE FUNCTION fn_handling_minutes(p_booking int, p_coefficient numeric DEFAULT 1) RETURNS numeric
LANGUAGE sql STABLE AS $$
    SELECT fn_minutes_for_lines(o.country_code, a.direction,
             (SELECT jsonb_agg(jsonb_build_object('goods_id', p.goods_id, 'pallet_type', p.pallet_type,
                                                  'pallet_count', p.pallet_count))
                FROM cargo_lines p WHERE p.booking_id = a.id),
             p_coefficient)
      FROM bookings a JOIN organisations o ON o.id = a.carrier_id
     WHERE a.id = p_booking
$$;

CREATE FUNCTION fn_book_slot(p_centre int, p_carrier int, p_vehicle int, p_driver int,
                             p_direction text, p_start timestamptz, p_lines jsonb)
RETURNS int LANGUAGE plpgsql AS $$
DECLARE
    v_country char(2);
    v_minutes int;
    v_end     timestamptz;
    v_cold    boolean;
    v_limit   int;
    v_booked  int;
    v_dock    int;
    v_id      int;
    v_local   timestamp := p_start AT TIME ZONE 'Europe/Warsaw';
BEGIN
    PERFORM fn_check_carrier(p_carrier);
    SELECT country_code INTO v_country FROM organisations WHERE id = p_carrier AND kind = 'carrier';
    IF v_country IS NULL THEN RAISE EXCEPTION 'Unknown carrier %', p_carrier; END IF;

    v_minutes := ceil(fn_minutes_for_lines(v_country, p_direction, p_lines) / 15.0) * 15;
    v_end := p_start + make_interval(mins => v_minutes);

    IF NOT EXISTS (SELECT 1 FROM centres c WHERE c.id = p_centre
                     AND v_local::time >= c.opens_at
                     AND (v_end AT TIME ZONE 'Europe/Warsaw')::time <= c.closes_at) THEN
        RAISE EXCEPTION 'Slot % – % is outside the opening hours', p_start, v_end;
    END IF;

    SELECT l.max_trucks INTO v_limit FROM hourly_limits l
     WHERE l.centre_id = p_centre
       AND l.weekday = extract(isodow FROM v_local)
       AND l.hour = extract(hour FROM v_local);
    SELECT count(*) INTO v_booked FROM bookings a
     WHERE a.centre_id = p_centre AND fn_status_occupies(a.status)
       AND date_trunc('hour', a.slot_start) = date_trunc('hour', p_start);
    IF v_limit IS NOT NULL AND v_booked >= v_limit THEN
        RAISE EXCEPTION 'The limit of trucks (%) in this hour has been reached', v_limit;
    END IF;

    SELECT bool_or(t.cold) INTO v_cold
      FROM jsonb_array_elements(p_lines) x JOIN goods t ON t.id = (x->>'goods_id')::int;

    SELECT r.id INTO v_dock FROM docks r
     WHERE r.centre_id = p_centre AND r.active AND (NOT v_cold OR r.cold)
       AND NOT EXISTS (SELECT 1 FROM bookings a
                        WHERE a.dock_id = r.id AND fn_status_occupies(a.status)
                          AND a.slot_start < v_end AND a.slot_end > p_start)
     ORDER BY r.cold, r.number
     LIMIT 1;
    IF v_dock IS NULL THEN RAISE EXCEPTION 'No free dock in the slot % – %', p_start, v_end; END IF;

    INSERT INTO bookings (number, centre_id, carrier_id, vehicle_id, driver_id, dock_id,
                          direction, slot_start, slot_end, planned_minutes)
    VALUES ('WRO/' || extract(year FROM v_local) || '/' || lpad(nextval('booking_number_seq')::text, 5, '0'),
            p_centre, p_carrier, p_vehicle, p_driver, v_dock, p_direction, p_start, v_end, v_minutes)
    RETURNING id INTO v_id;

    INSERT INTO cargo_lines (booking_id, goods_id, pallet_type, pallet_count)
    SELECT v_id, (x->>'goods_id')::int, x->>'pallet_type', (x->>'pallet_count')::int
      FROM jsonb_array_elements(p_lines) x;
    RETURN v_id;
END $$;

CREATE FUNCTION fn_assign_dock(p_booking int, p_now timestamptz, p_buffer numeric DEFAULT NULL,
                               p_min_share numeric DEFAULT 1) RETURNS int
LANGUAGE plpgsql AS $$
DECLARE
    a        bookings%ROWTYPE;
    v_base   numeric;
    v_buffer numeric;
    v_cold   boolean;
    w        record;
BEGIN
    SELECT * INTO a FROM bookings WHERE id = p_booking FOR UPDATE;
    v_base := fn_handling_minutes(p_booking);
    SELECT 1 + coalesce(p_buffer, c.buffer_percent) / 100.0 INTO v_buffer FROM centres c WHERE c.id = a.centre_id;
    SELECT coalesce(bool_or(t.cold), false) INTO v_cold
      FROM cargo_lines p JOIN goods t ON t.id = p.goods_id WHERE p.booking_id = p_booking;

    SELECT r.id AS dock_id, k.needed, l.gap INTO w
      FROM docks r
      JOIN centres c ON c.id = r.centre_id
      CROSS JOIN LATERAL (
          SELECT make_interval(secs => v_base * 60 * v_buffer
                   * fn_team_coefficient(fn_team_at_dock(r.id, p_now), p_now)) AS needed) k
      CROSS JOIN LATERAL (
          SELECT least(min(x.slot_start),
                   ((p_now AT TIME ZONE 'Europe/Warsaw')::date + c.closes_at) AT TIME ZONE 'Europe/Warsaw')
                 - p_now AS gap
            FROM bookings x
           WHERE x.dock_id = r.id AND x.id <> p_booking AND fn_status_occupies(x.status)
             AND x.slot_start >= p_now AND x.slot_end > p_now) l
     WHERE r.centre_id = a.centre_id AND r.active AND (NOT v_cold OR r.cold)
       AND l.gap >= k.needed * p_min_share
       AND (p_now AT TIME ZONE 'Europe/Warsaw')::time >= c.opens_at

       AND NOT EXISTS (SELECT 1 FROM bookings x
                        WHERE x.dock_id = r.id AND x.id <> p_booking AND fn_status_occupies(x.status)
                          AND x.slot_start < p_now + least(k.needed, l.gap) AND x.slot_end > p_now)

       AND NOT EXISTS (SELECT 1 FROM bookings x
                        WHERE x.dock_id = r.id AND x.id <> p_booking
                          AND x.status IN ('at_dock', 'in_progress'))
     ORDER BY l.gap >= k.needed DESC, CASE WHEN l.gap >= k.needed THEN l.gap ELSE -l.gap END, r.number
     LIMIT 1;

    IF w.dock_id IS NULL THEN RETURN NULL; END IF;

    UPDATE bookings
       SET dock_id = w.dock_id, slot_start = p_now, slot_end = p_now + least(w.needed, w.gap)
     WHERE id = p_booking;
    RETURN w.dock_id;
END $$;

CREATE FUNCTION fn_process_waiting(p_centre int, p_now timestamptz) RETURNS int
LANGUAGE plpgsql AS $$
DECLARE
    w       record;
    v_count int := 0;
BEGIN
    FOR w IN
        SELECT a.id, p_now - (SELECT min(e.event_time) FROM camera_events e
                               WHERE e.booking_id = a.id AND e.kind = 'entry') AS waits
          FROM bookings a
         WHERE a.centre_id = p_centre AND a.status IN ('in_yard', 'waiting_list')
         ORDER BY a.status = 'in_yard' DESC,
                  EXISTS (SELECT 1 FROM delay_reports z WHERE z.booking_id = a.id) DESC,
                  (SELECT min(e.event_time) FROM camera_events e WHERE e.booking_id = a.id AND e.kind = 'entry')
    LOOP
        IF fn_assign_dock(w.id, p_now,
                          CASE WHEN w.waits > interval '15 minutes' THEN 0 END,
                          CASE WHEN w.waits > interval '90 minutes' THEN 0.25
                               WHEN w.waits > interval '60 minutes' THEN 0.5
                               WHEN w.waits > interval '30 minutes' THEN 0.75
                               ELSE 1 END) IS NOT NULL THEN
            UPDATE bookings SET status = 'at_gate' WHERE id = w.id;
            v_count := v_count + 1;
        END IF;
    END LOOP;
    RETURN v_count;
END $$;

CREATE FUNCTION fn_find_slot(p_booking int, p_start timestamptz)
RETURNS TABLE (dock_id int, slot_start timestamptz) LANGUAGE sql STABLE AS $$
    SELECT w.id, g.start
      FROM bookings a
      JOIN centres c ON c.id = a.centre_id
      CROSS JOIN LATERAL (
          SELECT coalesce(bool_or(t.cold), false) AS cold
            FROM cargo_lines p JOIN goods t ON t.id = p.goods_id WHERE p.booking_id = a.id) t
      CROSS JOIN LATERAL generate_series(
          date_bin('15 minutes', p_start + interval '14 minutes 59 seconds', timestamptz '2000-01-01'),
          p_start + interval '2 days', interval '15 minutes') g(start)
      CROSS JOIN LATERAL (
          SELECT r.id FROM docks r
           WHERE r.centre_id = a.centre_id AND r.active AND (NOT t.cold OR r.cold)
             AND NOT EXISTS (SELECT 1 FROM bookings x
                              WHERE x.dock_id = r.id AND x.id <> a.id AND fn_status_occupies(x.status)
                                AND x.slot_start < g.start + make_interval(mins => a.planned_minutes) AND x.slot_end > g.start)
           ORDER BY r.cold, r.number LIMIT 1) w
     WHERE a.id = p_booking
       AND extract(isodow FROM g.start AT TIME ZONE 'Europe/Warsaw') <= 6
       AND (g.start AT TIME ZONE 'Europe/Warsaw')::time >= c.opens_at
       AND (g.start AT TIME ZONE 'Europe/Warsaw') + make_interval(mins => a.planned_minutes)
           <= (g.start AT TIME ZONE 'Europe/Warsaw')::date + c.closes_at
     ORDER BY g.start
     LIMIT 1
$$;

CREATE FUNCTION fn_report_delay(p_booking int, p_new_time timestamptz, p_now timestamptz)
RETURNS timestamptz LANGUAGE plpgsql AS $$
DECLARE
    a        bookings%ROWTYPE;
    v_length interval;
    v_start  timestamptz;
    v_dock   int;
BEGIN
    SELECT * INTO a FROM bookings WHERE id = p_booking FOR UPDATE;
    PERFORM fn_check_carrier(a.carrier_id);
    IF a.status <> 'planned' THEN RAISE EXCEPTION 'A delay can only be reported before arrival'; END IF;
    INSERT INTO delay_reports (booking_id, reported_at, new_time) VALUES (p_booking, p_now, p_new_time);

    v_length := make_interval(mins => a.planned_minutes);
    SELECT z.dock_id, z.slot_start INTO v_dock, v_start FROM fn_find_slot(p_booking, p_new_time) z;
    IF v_dock IS NOT NULL THEN
        UPDATE bookings SET dock_id = v_dock, slot_start = v_start, slot_end = v_start + v_length
         WHERE id = p_booking;
        RETURN v_start;
    END IF;
    RAISE EXCEPTION 'No free slot within 2 days';
END $$;

CREATE FUNCTION fn_process_overruns(p_centre int, p_now timestamptz) RETURNS int
LANGUAGE plpgsql AS $$
DECLARE
    x       record;
    v_count int := 0;
BEGIN
    PERFORM set_config('dockflow.now', p_now::text, true);
    UPDATE bookings a
       SET slot_end = n.boundary
      FROM (SELECT y.id, least(p_now + interval '15 minutes',
                               (SELECT min(z.slot_start) FROM bookings z
                                 WHERE z.dock_id = y.dock_id AND z.id <> y.id
                                   AND fn_status_occupies(z.status) AND z.slot_start >= y.slot_end)) AS boundary
              FROM bookings y
             WHERE y.centre_id = p_centre AND y.status IN ('at_dock', 'in_progress') AND y.slot_end <= p_now) n
     WHERE a.id = n.id AND n.boundary > a.slot_end;

    UPDATE bookings a SET slot_end = p_now
     WHERE a.centre_id = p_centre AND a.status = 'planned'
       AND a.slot_start + interval '30 minutes' <= p_now AND a.slot_end > p_now;

    FOR x IN
        SELECT a.id FROM bookings a
         WHERE a.centre_id = p_centre AND a.status IN ('at_gate', 'in_yard') AND a.slot_start <= p_now
           AND EXISTS (SELECT 1 FROM bookings y WHERE y.dock_id = a.dock_id AND y.id <> a.id
                          AND y.status IN ('at_dock', 'in_progress'))
         ORDER BY a.slot_start
    LOOP
        IF fn_assign_dock(x.id, p_now, 0, 0.25) IS NOT NULL THEN
            UPDATE bookings SET status = 'at_gate' WHERE id = x.id;
            v_count := v_count + 1;
        END IF;
    END LOOP;
    RETURN v_count;
END $$;

CREATE FUNCTION fn_rebook_waiting(p_centre int, p_now timestamptz) RETURNS int
LANGUAGE plpgsql AS $$
DECLARE
    x       record;
    v_count int := 0;
BEGIN
    PERFORM set_config('dockflow.now', p_now::text, true);
    FOR x IN
        SELECT a.id, a.planned_minutes FROM bookings a JOIN centres c ON c.id = a.centre_id
         WHERE a.centre_id = p_centre AND a.status = 'waiting_list'
           AND (p_now AT TIME ZONE 'Europe/Warsaw')::time >= c.closes_at - interval '1 hour'
         ORDER BY a.slot_start
    LOOP
        UPDATE bookings a
           SET dock_id = z.dock_id, slot_start = z.slot_start, status = 'in_yard',
               slot_end = z.slot_start + make_interval(mins => x.planned_minutes)
          FROM fn_find_slot(x.id, p_now) z
         WHERE a.id = x.id;
        IF FOUND THEN v_count := v_count + 1; END IF;
    END LOOP;
    RETURN v_count;
END $$;

CREATE FUNCTION fn_mark_no_show(p_now timestamptz) RETURNS int
LANGUAGE plpgsql AS $$
DECLARE v_count int;
BEGIN
    PERFORM set_config('dockflow.now', p_now::text, true);
    WITH n AS (
        UPDATE bookings SET status = 'no_show'
         WHERE status = 'planned'
           AND slot_start + make_interval(mins => planned_minutes + 30) < p_now
        RETURNING id
    )
    INSERT INTO penalties (booking_id, kind, charged_at)
    SELECT id, 'no_show', p_now FROM n
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_count = ROW_COUNT;
    RETURN v_count;
END $$;

CREATE FUNCTION trg_status_history() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' OR NEW.status IS DISTINCT FROM OLD.status THEN
        INSERT INTO status_history (booking_id, from_status, to_status, changed_at, user_name, reason)
        VALUES (NEW.id, CASE WHEN TG_OP = 'UPDATE' THEN OLD.status END, NEW.status, fn_now(),
                coalesce(current_setting('dockflow.user', true), current_user),
                nullif(current_setting('dockflow.reason', true), ''));
    END IF;
    RETURN NULL;
END $$;
CREATE TRIGGER bookings_history AFTER INSERT OR UPDATE OF status ON bookings
    FOR EACH ROW EXECUTE FUNCTION trg_status_history();

CREATE FUNCTION trg_event_assign() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.booking_id IS NULL THEN
        SELECT a.id INTO NEW.booking_id
          FROM bookings a
          JOIN vehicles p ON p.id = a.vehicle_id
          JOIN cameras k ON k.id = NEW.camera_id AND k.centre_id = a.centre_id
         WHERE p.plate = NEW.plate_read
           AND CASE NEW.kind
                   WHEN 'entry' THEN (a.status IN ('at_gate', 'in_yard', 'waiting_list', 'at_dock', 'in_progress')
                         AND a.slot_start > NEW.event_time - interval '24 hours')
                        OR (a.status IN ('planned', 'no_show') AND (a.slot_start AT TIME ZONE 'Europe/Warsaw')::date
                                                         = (NEW.event_time AT TIME ZONE 'Europe/Warsaw')::date)
                   WHEN 'docked' THEN a.status IN ('at_gate', 'in_yard', 'waiting_list')
                   ELSE a.status IN ('at_dock', 'in_progress', 'finished')
               END
         ORDER BY a.status = 'no_show', a.status = 'planned', abs(extract(epoch FROM a.slot_start - NEW.event_time))
         LIMIT 1;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER events_assign BEFORE INSERT ON camera_events
    FOR EACH ROW EXECUTE FUNCTION trg_event_assign();

CREATE FUNCTION trg_event_process() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    a          bookings%ROWTYPE;
    v_reported boolean;
BEGIN
    IF NEW.booking_id IS NULL THEN
        RAISE NOTICE 'Vehicle % without a booking, alert for gate security', NEW.plate_read;
        RETURN NULL;
    END IF;
    PERFORM set_config('dockflow.now', NEW.event_time::text, true);
    PERFORM set_config('dockflow.user', 'camera ' || NEW.camera_id, true);
    SELECT * INTO a FROM bookings WHERE id = NEW.booking_id;

    IF NEW.kind = 'entry' AND a.status = 'planned' THEN
        UPDATE bookings SET status = 'at_gate' WHERE id = a.id;
        v_reported := EXISTS (SELECT 1 FROM delay_reports z WHERE z.booking_id = a.id);
        IF NEW.event_time > a.slot_start + interval '30 minutes' AND NOT v_reported THEN
            INSERT INTO penalties (booking_id, kind, charged_at) VALUES (a.id, 'late', NEW.event_time)
            ON CONFLICT DO NOTHING;
        END IF;

        IF NEW.event_time < a.slot_start - interval '5 minutes' OR NEW.event_time > a.slot_start + interval '15 minutes' THEN
            IF fn_assign_dock(a.id, NEW.event_time) IS NULL THEN
                UPDATE bookings
                   SET status = CASE WHEN NEW.event_time < a.slot_start THEN 'in_yard' ELSE 'waiting_list' END
                 WHERE id = a.id;
            END IF;
        END IF;
    ELSIF NEW.kind = 'entry' AND a.status = 'no_show' THEN
        UPDATE bookings SET status = 'waiting_list' WHERE id = a.id;
        IF fn_assign_dock(a.id, NEW.event_time) IS NOT NULL THEN
            UPDATE bookings SET status = 'at_gate' WHERE id = a.id;
        END IF;
    ELSIF NEW.kind = 'docked' THEN
        UPDATE bookings SET status = 'at_dock' WHERE id = a.id;
    ELSIF NEW.kind = 'exit' THEN
        UPDATE bookings SET status = 'exit' WHERE id = a.id;
    END IF;
    RETURN NULL;
END $$;
CREATE TRIGGER events_process AFTER INSERT ON camera_events
    FOR EACH ROW EXECUTE FUNCTION trg_event_process();

CREATE FUNCTION trg_operation() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE v_centre int;
BEGIN
    IF TG_OP = 'INSERT' THEN
        PERFORM set_config('dockflow.now', NEW.start::text, true);
        UPDATE bookings SET status = 'in_progress' WHERE id = NEW.booking_id;
    ELSIF NEW.finish IS NOT NULL AND OLD.finish IS NULL THEN
        PERFORM set_config('dockflow.now', NEW.finish::text, true);

        UPDATE bookings a
           SET status = 'finished',
               slot_end = greatest(a.slot_start + interval '1 minute',
                                   least(NEW.finish, (SELECT min(x.slot_start) FROM bookings x
                                                       WHERE x.dock_id = a.dock_id AND x.id <> a.id
                                                         AND fn_status_occupies(x.status) AND x.slot_start >= a.slot_start)))
         WHERE a.id = NEW.booking_id
        RETURNING a.centre_id INTO v_centre;
        PERFORM fn_process_waiting(v_centre, NEW.finish);
    END IF;
    RETURN NULL;
END $$;
CREATE TRIGGER operations_status AFTER INSERT OR UPDATE OF finish ON dock_operations
    FOR EACH ROW EXECUTE FUNCTION trg_operation();

CREATE FUNCTION trg_audit() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO audit_log (table_name, operation, user_name, old_data, new_data)
    VALUES (TG_TABLE_NAME, TG_OP, coalesce(current_setting('dockflow.user', true), current_user),
            CASE WHEN TG_OP <> 'INSERT' THEN to_jsonb(OLD) END,
            CASE WHEN TG_OP <> 'DELETE' THEN to_jsonb(NEW) END);
    RETURN NULL;
END $$;
CREATE TRIGGER audit_bookings AFTER INSERT OR UPDATE OR DELETE ON bookings
    FOR EACH ROW EXECUTE FUNCTION trg_audit();
CREATE TRIGGER audit_penalties AFTER INSERT OR UPDATE OR DELETE ON penalties
    FOR EACH ROW EXECUTE FUNCTION trg_audit();
CREATE TRIGGER audit_operations AFTER INSERT OR UPDATE OR DELETE ON dock_operations
    FOR EACH ROW EXECUTE FUNCTION trg_audit();
CREATE TRIGGER audit_users AFTER INSERT OR UPDATE OR DELETE ON users
    FOR EACH ROW EXECUTE FUNCTION trg_audit();

CREATE VIEW v_visits AS
SELECT a.id AS booking_id, a.centre_id, a.direction, a.slot_start, o.country_code, op.team_id,
       CASE WHEN extract(hour FROM z.docked AT TIME ZONE 'Europe/Warsaw') < 14 THEN 1 ELSE 2 END AS shift,
       z.entry, z.docked, op.start, op.finish, z.undocked, z.exit,
       extract(epoch FROM z.docked - z.entry) / 60 AS waiting_minutes,
       extract(epoch FROM op.start - z.docked) / 60 AS prep_minutes,
       extract(epoch FROM op.finish - op.start) / 60 AS operation_minutes,
       extract(epoch FROM z.exit - op.finish) / 60 AS closing_minutes,
       extract(epoch FROM z.exit - z.entry) / 60 AS stay_minutes,
       op.pallets_handled, op.breakdown
  FROM bookings a
  JOIN organisations o ON o.id = a.carrier_id
  JOIN dock_operations op ON op.booking_id = a.id
  JOIN LATERAL (
      SELECT min(event_time) FILTER (WHERE kind = 'entry')    AS entry,
             min(event_time) FILTER (WHERE kind = 'docked')   AS docked,
             max(event_time) FILTER (WHERE kind = 'undocked') AS undocked,
             max(event_time) FILTER (WHERE kind = 'exit')     AS exit
        FROM camera_events e WHERE e.booking_id = a.id) z ON true;

CREATE VIEW v_daily_kpi AS
SELECT a.centre_id, (a.slot_start AT TIME ZONE 'Europe/Warsaw')::date AS day,
       count(*) AS bookings,
       count(*) FILTER (WHERE a.status = 'no_show') AS no_show,
       round(avg(w.stay_minutes)::numeric, 1) AS avg_stay_minutes,
       round(100.0 * count(*) FILTER (WHERE extract(hour FROM w.entry AT TIME ZONE 'Europe/Warsaw') BETWEEN 6 AND 8)
             / nullif(count(w.entry), 0), 1) AS morning_arrivals_pct
  FROM bookings a LEFT JOIN v_visits w ON w.booking_id = a.id
 GROUP BY 1, 2;

CREATE VIEW v_team_report AS
WITH measured AS MATERIALIZED (
    SELECT w.*, date_trunc('month', w.start AT TIME ZONE 'Europe/Warsaw')::date AS month,
           fn_handling_minutes(w.booking_id) AS expected_minutes,
           w.prep_minutes + w.operation_minutes AS actual_minutes
      FROM v_visits w WHERE NOT w.breakdown
), downtime AS (
    SELECT g.*, row_number() OVER (PARTITION BY g.team_id, g.month ORDER BY g.cnt DESC) AS rank,
           sum(g.cnt) OVER (PARTITION BY g.team_id, g.month) AS total
      FROM (SELECT op.team_id, date_trunc('month', op.start AT TIME ZONE 'Europe/Warsaw')::date AS month,
                   p.reason_code, count(*) AS cnt
              FROM downtimes p JOIN dock_operations op ON op.id = p.operation_id
             GROUP BY 1, 2, 3) g
)
SELECT b.name AS team, o.month, count(*) AS operations,
       round(sum(o.actual_minutes) / sum(o.expected_minutes), 2) AS coefficient,
       round(avg(o.prep_minutes)::numeric, 1) AS avg_prep_minutes,
       round((sum(o.operation_minutes) / sum(o.pallets_handled))::numeric, 2) AS min_per_pallet,
       round(100.0 * count(*) FILTER (WHERE o.shift = 2 AND o.actual_minutes > 1.2 * o.expected_minutes)
             / nullif(count(*) FILTER (WHERE o.actual_minutes > 1.2 * o.expected_minutes), 0), 0) AS afternoon_delay_pct,
       (SELECT p.reason_code || ' (' || round(100.0 * p.cnt / p.total) || '%)'
          FROM downtime p WHERE p.team_id = o.team_id AND p.month = o.month AND p.rank = 1) AS main_reason
  FROM measured o JOIN teams b ON b.id = o.team_id
 GROUP BY b.name, o.team_id, o.month;

CREATE FUNCTION fn_recalculate_model(p_now timestamptz, p_days int DEFAULT 90) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN

    WITH samples AS (
        SELECT p.goods_id, a.direction, p.pallet_type,
               extract(epoch FROM op.finish - op.start) / 60 / op.pallets_handled AS mpp
          FROM dock_operations op
          JOIN bookings a ON a.id = op.booking_id
          JOIN cargo_lines p ON p.booking_id = a.id
         WHERE op.finish BETWEEN p_now - make_interval(days => p_days) AND p_now
           AND NOT op.breakdown AND op.pallets_handled > 0
           AND (SELECT count(*) FROM cargo_lines q WHERE q.booking_id = a.id) = 1
    ), medians AS (
        SELECT goods_id, direction, pallet_type, percentile_cont(0.5) WITHIN GROUP (ORDER BY mpp) AS med
          FROM samples GROUP BY 1, 2, 3
    )
    INSERT INTO time_model (goods_id, direction, pallet_type, min_per_pallet, sample_count, recalculated_at)
    SELECT p.goods_id, p.direction, p.pallet_type, round(avg(p.mpp)::numeric, 2), count(*), p_now
      FROM samples p JOIN medians m USING (goods_id, direction, pallet_type)
     WHERE p.mpp <= 3 * m.med
     GROUP BY 1, 2, 3
    ON CONFLICT (goods_id, direction, pallet_type) DO UPDATE
       SET min_per_pallet = EXCLUDED.min_per_pallet, sample_count = EXCLUDED.sample_count,
           recalculated_at = EXCLUDED.recalculated_at;

    INSERT INTO document_model (country_code, doc_minutes, sample_count, recalculated_at)
    SELECT w.country_code, round(percentile_cont(0.5) WITHIN GROUP (ORDER BY w.prep_minutes)::numeric, 1),
           count(*), p_now
      FROM v_visits w
     WHERE w.start BETWEEN p_now - make_interval(days => p_days) AND p_now AND w.prep_minutes >= 0
     GROUP BY w.country_code
    ON CONFLICT (country_code) DO UPDATE
       SET doc_minutes = EXCLUDED.doc_minutes, sample_count = EXCLUDED.sample_count,
           recalculated_at = EXCLUDED.recalculated_at;

    INSERT INTO team_coefficients (team_id, month, coefficient, operation_count)
    SELECT w.team_id, date_trunc('month', w.start AT TIME ZONE 'Europe/Warsaw')::date,
           round((sum(w.prep_minutes + w.operation_minutes) / sum(fn_handling_minutes(w.booking_id)))::numeric, 2),
           count(*)
      FROM v_visits w
     WHERE w.start BETWEEN p_now - make_interval(days => p_days) AND p_now AND NOT w.breakdown
     GROUP BY 1, 2
    ON CONFLICT (team_id, month) DO UPDATE
       SET coefficient = EXCLUDED.coefficient, operation_count = EXCLUDED.operation_count;
END $$;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pg_cron') THEN
        PERFORM cron.schedule('dockflow-no-show', '*/5 * * * *', 'SELECT dockflow.fn_mark_no_show(now())');
        PERFORM cron.schedule('dockflow-model', '0 3 * * *', 'SELECT dockflow.fn_recalculate_model(now())');
    ELSE
        RAISE NOTICE 'pg_cron is not available, jobs are run by the application';
    END IF;
END $$;
