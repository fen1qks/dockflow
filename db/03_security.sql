SET search_path = dockflow;

DO $$
DECLARE r text;
BEGIN
    FOREACH r IN ARRAY ARRAY['df_admin','df_manager','df_dispatcher','df_security',
                             'df_team_leader','df_forwarder','df_driver','df_camera'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('CREATE ROLE %I NOLOGIN', r);
        END IF;
    END LOOP;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'df_app') THEN
        CREATE ROLE df_app LOGIN NOINHERIT PASSWORD 'change-me';
    END IF;
END $$;
GRANT df_admin, df_manager, df_dispatcher, df_security, df_team_leader,
      df_forwarder, df_driver, df_camera TO df_app;

REVOKE ALL ON ALL TABLES IN SCHEMA dockflow FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA dockflow FROM PUBLIC;
GRANT USAGE ON SCHEMA dockflow TO df_admin, df_manager, df_dispatcher, df_security,
      df_team_leader, df_forwarder, df_driver, df_camera;

GRANT SELECT ON countries, goods, pallet_types, downtime_reasons, centres, docks, organisations
      TO df_manager, df_dispatcher, df_security, df_team_leader, df_forwarder, df_driver;

GRANT ALL ON ALL TABLES IN SCHEMA dockflow TO df_admin;
GRANT ALL ON ALL SEQUENCES IN SCHEMA dockflow TO df_admin;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA dockflow TO df_admin;

GRANT SELECT ON ALL TABLES IN SCHEMA dockflow TO df_manager;
GRANT EXECUTE ON FUNCTION fn_recalculate_model(timestamptz, int) TO df_manager;

GRANT SELECT ON bookings, cargo_lines, vehicles, drivers, camera_events, dock_operations,
      downtimes, status_history, delay_reports, penalties, teams, team_schedule,
      v_visits, v_daily_kpi TO df_dispatcher;
GRANT UPDATE (status, dock_id, slot_start, slot_end) ON bookings TO df_dispatcher;
GRANT INSERT ON camera_events TO df_dispatcher;
GRANT USAGE ON SEQUENCE camera_events_id_seq TO df_dispatcher;
GRANT EXECUTE ON FUNCTION fn_assign_dock(int, timestamptz, numeric, numeric), fn_process_waiting(int, timestamptz)
      TO df_dispatcher;

GRANT SELECT ON bookings, vehicles TO df_security;
GRANT INSERT ON camera_events TO df_security;
GRANT USAGE ON SEQUENCE camera_events_id_seq TO df_security;

GRANT SELECT ON bookings, cargo_lines, dock_operations, downtimes TO df_team_leader;
GRANT INSERT, UPDATE (finish, pallets_handled, damages, breakdown) ON dock_operations TO df_team_leader;
GRANT INSERT ON downtimes TO df_team_leader;
GRANT USAGE ON SEQUENCE dock_operations_id_seq, downtimes_id_seq TO df_team_leader;

GRANT SELECT, INSERT, UPDATE ON vehicles, drivers TO df_forwarder;
GRANT USAGE ON SEQUENCE vehicles_id_seq, drivers_id_seq TO df_forwarder;
GRANT SELECT ON bookings, cargo_lines, penalties, delay_reports TO df_forwarder;
GRANT EXECUTE ON FUNCTION fn_book_slot(int, int, int, int, text, timestamptz, jsonb),
      fn_report_delay(int, timestamptz, timestamptz) TO df_forwarder;

GRANT SELECT ON bookings TO df_driver;
GRANT EXECUTE ON FUNCTION fn_report_delay(int, timestamptz, timestamptz) TO df_driver;

GRANT INSERT ON camera_events TO df_camera;
GRANT USAGE ON SEQUENCE camera_events_id_seq TO df_camera;

GRANT EXECUTE ON FUNCTION fn_org(), fn_status_occupies(text), fn_now(), fn_handling_minutes(int, numeric),
      fn_minutes_for_lines(char, text, jsonb, numeric), fn_min_per_pallet(int, text, text),
      fn_document_minutes(char), fn_team_coefficient(int, timestamptz), fn_team_at_dock(int, timestamptz)
      TO df_manager, df_dispatcher, df_security, df_team_leader, df_forwarder, df_driver, df_camera;

ALTER FUNCTION fn_book_slot(int, int, int, int, text, timestamptz, jsonb) SECURITY DEFINER SET search_path = dockflow;
ALTER FUNCTION fn_report_delay(int, timestamptz, timestamptz) SECURITY DEFINER SET search_path = dockflow;
ALTER FUNCTION fn_assign_dock(int, timestamptz, numeric, numeric) SECURITY DEFINER SET search_path = dockflow;
ALTER FUNCTION fn_process_waiting(int, timestamptz) SECURITY DEFINER SET search_path = dockflow;
ALTER FUNCTION trg_status_history() SECURITY DEFINER SET search_path = dockflow;
ALTER FUNCTION trg_event_assign() SECURITY DEFINER SET search_path = dockflow;
ALTER FUNCTION trg_event_process() SECURITY DEFINER SET search_path = dockflow;
ALTER FUNCTION trg_operation() SECURITY DEFINER SET search_path = dockflow;
ALTER FUNCTION trg_audit() SECURITY DEFINER SET search_path = dockflow;

ALTER TABLE bookings ENABLE ROW LEVEL SECURITY;
CREATE POLICY bookings_operator ON bookings
    TO df_admin, df_manager, df_dispatcher, df_security, df_team_leader
    USING (centre_id IN (SELECT c.id FROM centres c WHERE c.organisation_id = fn_org()));
CREATE POLICY bookings_carrier ON bookings FOR SELECT
    TO df_forwarder, df_driver
    USING (carrier_id = fn_org());

ALTER TABLE vehicles ENABLE ROW LEVEL SECURITY;
CREATE POLICY vehicles_operator ON vehicles FOR SELECT
    TO df_admin, df_manager, df_dispatcher, df_security USING (true);
CREATE POLICY vehicles_carrier ON vehicles
    TO df_forwarder USING (carrier_id = fn_org()) WITH CHECK (carrier_id = fn_org());

ALTER TABLE drivers ENABLE ROW LEVEL SECURITY;
CREATE POLICY drivers_operator ON drivers FOR SELECT
    TO df_admin, df_manager, df_dispatcher USING (true);
CREATE POLICY drivers_carrier ON drivers
    TO df_forwarder USING (carrier_id = fn_org()) WITH CHECK (carrier_id = fn_org());

ALTER TABLE penalties ENABLE ROW LEVEL SECURITY;
CREATE POLICY penalties_by_booking ON penalties USING (booking_id IN (SELECT id FROM bookings));
ALTER TABLE cargo_lines ENABLE ROW LEVEL SECURITY;
CREATE POLICY cargo_lines_by_booking ON cargo_lines USING (booking_id IN (SELECT id FROM bookings));
ALTER TABLE delay_reports ENABLE ROW LEVEL SECURITY;
CREATE POLICY delay_reports_by_booking ON delay_reports USING (booking_id IN (SELECT id FROM bookings));

ALTER VIEW v_visits SET (security_invoker = true);
ALTER VIEW v_daily_kpi SET (security_invoker = true);
ALTER VIEW v_team_report SET (security_invoker = true);
