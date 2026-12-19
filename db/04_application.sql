SET search_path = dockflow;

CREATE TABLE accounts (
    user_id             int PRIMARY KEY REFERENCES users ON DELETE CASCADE,
    driver_id           int REFERENCES drivers,
    password_hash       varchar(200) NOT NULL,
    totp_secret         varchar(64),
    totp_enabled        boolean NOT NULL DEFAULT false,
    failed_attempts     smallint NOT NULL DEFAULT 0 CHECK (failed_attempts >= 0),
    locked_until        timestamptz,
    CHECK (NOT totp_enabled OR totp_secret IS NOT NULL)
);

CREATE TABLE settings (
    key                 varchar(40) PRIMARY KEY,
    value               varchar(200) NOT NULL
);

CREATE TABLE sent_reports (
    month               date PRIMARY KEY CHECK (extract(day FROM month) = 1),
    sent_at             timestamptz NOT NULL,
    recipients          varchar(400) NOT NULL
);

CREATE TABLE simulation_plan (
    booking_id          int PRIMARY KEY REFERENCES bookings ON DELETE CASCADE,
    arrival             timestamptz,
    report_at           timestamptz,
    doc_factor          real NOT NULL,
    equipment_factor    real NOT NULL,
    operation_factor    real NOT NULL,
    breakdown           boolean NOT NULL
);

CREATE FUNCTION fn_free_slots(p_centre int, p_carrier int, p_direction text, p_day date, p_lines jsonb,
                              p_now timestamptz)
RETURNS TABLE (slot_start timestamptz, slot_end timestamptz, dock varchar, booked int, hour_limit int)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = dockflow AS $$
DECLARE
    v_country   char(2);
    v_minutes   int;
    v_cold      boolean;
BEGIN
    PERFORM fn_check_carrier(p_carrier);
    SELECT o.country_code INTO v_country FROM organisations o WHERE o.id = p_carrier;
    v_minutes := ceil(fn_minutes_for_lines(v_country, p_direction, p_lines) / 15.0) * 15;
    SELECT bool_or(t.cold) INTO v_cold
      FROM jsonb_array_elements(p_lines) x JOIN goods t ON t.id = (x->>'goods_id')::int;

    RETURN QUERY
    SELECT s.starts_at, s.starts_at + make_interval(mins => v_minutes), w.number, z.cnt, l.max_trucks::int
      FROM centres c
      CROSS JOIN LATERAL (
          SELECT g AT TIME ZONE 'Europe/Warsaw' AS starts_at, g AS local_time
            FROM generate_series(p_day + c.opens_at,
                                 p_day + c.closes_at - make_interval(mins => v_minutes),
                                 interval '15 minutes') g) s
      JOIN hourly_limits l ON l.centre_id = c.id AND l.weekday = extract(isodow FROM s.local_time)
                             AND l.hour = extract(hour FROM s.local_time)
      CROSS JOIN LATERAL (
          SELECT count(*)::int AS cnt FROM bookings a
           WHERE a.centre_id = c.id AND fn_status_occupies(a.status)
             AND a.slot_start >= date_trunc('hour', s.starts_at) AND a.slot_start < date_trunc('hour', s.starts_at) + interval '1 hour') z
      LEFT JOIN LATERAL (
          SELECT r.number FROM docks r
           WHERE r.centre_id = c.id AND r.active AND (NOT v_cold OR r.cold)
             AND NOT EXISTS (SELECT 1 FROM bookings a
                              WHERE a.dock_id = r.id AND fn_status_occupies(a.status)
                                AND a.slot_start < s.starts_at + make_interval(mins => v_minutes) AND a.slot_end > s.starts_at)
           ORDER BY r.cold, r.number LIMIT 1) w ON true
     WHERE c.id = p_centre AND s.starts_at > p_now
     ORDER BY s.starts_at;
END $$;

CREATE FUNCTION fn_change_dock(p_booking int, p_dock int, p_now timestamptz) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = dockflow AS $$
DECLARE
    a           bookings%ROWTYPE;
    v_start     timestamptz;
    v_length    interval;
BEGIN
    SELECT * INTO a FROM bookings WHERE id = p_booking FOR UPDATE;
    IF a.status NOT IN ('planned', 'at_gate', 'in_yard', 'waiting_list') THEN
        RAISE EXCEPTION 'The dock cannot be changed in status %', a.status;
    END IF;
    IF EXISTS (SELECT 1 FROM cargo_lines p JOIN goods t ON t.id = p.goods_id
                WHERE p.booking_id = a.id AND t.cold)
       AND NOT (SELECT cold FROM docks WHERE id = p_dock) THEN
        RAISE EXCEPTION 'Refrigerated goods need a cold dock';
    END IF;
    v_start := CASE WHEN a.status = 'planned' THEN a.slot_start ELSE p_now END;
    v_length := make_interval(mins => a.planned_minutes);
    UPDATE bookings
       SET dock_id = p_dock, slot_start = v_start, slot_end = v_start + v_length,
           status = CASE WHEN a.status = 'planned' THEN a.status ELSE 'at_gate' END
     WHERE id = a.id;
EXCEPTION WHEN exclusion_violation THEN
    RAISE EXCEPTION 'The dock is occupied at that time';
END $$;

CREATE FUNCTION fn_indicators(p_start date, p_end date)
RETURNS TABLE (bookings bigint, no_show bigint, operations bigint, stay numeric, waiting numeric,
               preparation numeric, operation numeric, closing numeric, peak numeric)
LANGUAGE sql STABLE AS $$
    SELECT (SELECT count(*) FROM bookings a WHERE a.slot_start >= p_start AND a.slot_start < p_end),
           (SELECT count(*) FROM bookings a WHERE a.slot_start >= p_start AND a.slot_start < p_end AND a.status = 'no_show'),
           count(*), round(avg(w.stay_minutes)::numeric, 0), round(avg(w.waiting_minutes)::numeric, 0),
           round(avg(w.prep_minutes)::numeric, 0), round(avg(w.operation_minutes)::numeric, 0),
           round(avg(w.closing_minutes)::numeric, 0),
           round(100.0 * count(*) FILTER (WHERE extract(hour FROM w.entry AT TIME ZONE 'Europe/Warsaw') < 9)
                 / nullif(count(*), 0), 0)
      FROM v_visits w WHERE w.slot_start >= p_start AND w.slot_start < p_end
$$;

GRANT USAGE ON SCHEMA dockflow TO df_app;
GRANT SELECT ON users, organisations, accounts, cameras, settings, centres TO df_app;
GRANT UPDATE (failed_attempts, locked_until, totp_secret, totp_enabled) ON accounts TO df_app;

REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA dockflow FROM PUBLIC;
GRANT ALL ON ALL TABLES IN SCHEMA dockflow TO df_admin;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA dockflow TO df_admin;
REVOKE SELECT ON accounts FROM df_manager;

GRANT EXECUTE ON FUNCTION fn_free_slots(int, int, text, date, jsonb, timestamptz) TO df_forwarder, df_dispatcher;
GRANT EXECUTE ON FUNCTION fn_change_dock(int, int, timestamptz) TO df_dispatcher;
GRANT EXECUTE ON FUNCTION fn_indicators(date, date) TO df_manager;
GRANT EXECUTE ON FUNCTION fn_check_carrier(int) TO df_forwarder, df_driver, df_dispatcher;

GRANT SELECT ON sent_reports TO df_manager;
GRANT INSERT, UPDATE ON sent_reports TO df_manager;
GRANT SELECT ON dock_operations, teams, team_schedule, camera_events TO df_security;
GRANT SELECT ON vehicles, teams, team_schedule, team_coefficients, camera_events TO df_team_leader;
GRANT SELECT ON vehicles, cargo_lines, delay_reports TO df_driver;
GRANT SELECT ON status_history TO df_forwarder;
GRANT SELECT ON cameras TO df_security, df_dispatcher;
GRANT SELECT ON hourly_limits TO df_dispatcher, df_forwarder;

CREATE POLICY vehicles_team_leader ON vehicles FOR SELECT TO df_team_leader USING (true);
CREATE POLICY vehicles_driver ON vehicles FOR SELECT TO df_driver USING (carrier_id = fn_org());
CREATE POLICY bookings_driver ON bookings AS RESTRICTIVE FOR SELECT TO df_driver
    USING (driver_id = nullif(current_setting('dockflow.driver_id', true), '')::int);

ALTER TABLE status_history ENABLE ROW LEVEL SECURITY;
CREATE POLICY status_history_by_booking ON status_history USING (booking_id IN (SELECT id FROM bookings));

GRANT SELECT ON time_model, document_model TO df_dispatcher, df_forwarder;
ALTER FUNCTION fn_recalculate_model(timestamptz, int) SECURITY DEFINER SET search_path = dockflow;
ALTER FUNCTION fn_handling_minutes(int, numeric) SECURITY DEFINER SET search_path = dockflow;
REVOKE EXECUTE ON FUNCTION fn_handling_minutes(int, numeric) FROM df_forwarder, df_driver, df_camera, df_security;
