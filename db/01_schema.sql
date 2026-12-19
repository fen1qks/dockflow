DROP SCHEMA IF EXISTS dockflow CASCADE;
CREATE SCHEMA dockflow;
SET search_path = dockflow;

CREATE TABLE countries (
    code                char(2) PRIMARY KEY,
    name                varchar(60) NOT NULL,
    default_doc_minutes smallint NOT NULL CHECK (default_doc_minutes BETWEEN 0 AND 120)
);

CREATE TABLE goods (
    id                  serial PRIMARY KEY,
    name                varchar(60) NOT NULL UNIQUE,
    cold                boolean NOT NULL DEFAULT false,
    default_min_per_pallet numeric(4,2) NOT NULL CHECK (default_min_per_pallet > 0)
);

CREATE TABLE pallet_types (
    code                varchar(4) PRIMARY KEY,
    name                varchar(40) NOT NULL
);

CREATE TABLE downtime_reasons (
    code                varchar(20) PRIMARY KEY,
    name                varchar(80) NOT NULL
);

CREATE TABLE organisations (
    id                  serial PRIMARY KEY,
    name                varchar(120) NOT NULL,
    tax_id              varchar(20) NOT NULL UNIQUE,
    country_code        char(2) NOT NULL REFERENCES countries,
    kind                varchar(12) NOT NULL CHECK (kind IN ('operator', 'carrier'))
);

CREATE TABLE centres (
    id                  serial PRIMARY KEY,
    organisation_id     int NOT NULL REFERENCES organisations,
    name                varchar(120) NOT NULL,
    address             varchar(200) NOT NULL,
    opens_at            time NOT NULL,
    closes_at           time NOT NULL,
    buffer_percent      smallint NOT NULL DEFAULT 30 CHECK (buffer_percent BETWEEN 0 AND 100),
    CHECK (closes_at > opens_at)
);

CREATE TABLE docks (
    id                  serial PRIMARY KEY,
    centre_id           int NOT NULL REFERENCES centres,
    number              varchar(10) NOT NULL,
    cold                boolean NOT NULL DEFAULT false,
    active              boolean NOT NULL DEFAULT true,
    UNIQUE (centre_id, number)
);

CREATE TABLE hourly_limits (
    centre_id           int NOT NULL REFERENCES centres,
    weekday             smallint NOT NULL CHECK (weekday BETWEEN 1 AND 7),
    hour                smallint NOT NULL CHECK (hour BETWEEN 0 AND 23),
    max_trucks          smallint NOT NULL CHECK (max_trucks > 0),
    PRIMARY KEY (centre_id, weekday, hour)
);

CREATE TABLE cameras (
    id                  serial PRIMARY KEY,
    centre_id           int NOT NULL REFERENCES centres,
    dock_id             int REFERENCES docks,
    kind                varchar(6) NOT NULL CHECK (kind IN ('gate', 'dock')),
    api_key_hash        varchar(128) NOT NULL,
    active              boolean NOT NULL DEFAULT true,
    CHECK ((kind = 'gate' AND dock_id IS NULL) OR (kind = 'dock' AND dock_id IS NOT NULL))
);

CREATE TABLE users (
    id                  serial PRIMARY KEY,
    organisation_id     int NOT NULL REFERENCES organisations,
    keycloak_id         uuid NOT NULL UNIQUE,
    email               varchar(120) NOT NULL UNIQUE,
    role                varchar(12) NOT NULL CHECK (role IN
                        ('admin','manager','dispatcher','security','team_leader','forwarder','driver')),
    active              boolean NOT NULL DEFAULT true
);

CREATE TABLE teams (
    id                  serial PRIMARY KEY,
    centre_id           int NOT NULL REFERENCES centres,
    name                varchar(20) NOT NULL,
    UNIQUE (centre_id, name)
);

CREATE TABLE workers (
    id                  serial PRIMARY KEY,
    centre_id           int NOT NULL REFERENCES centres,
    first_name          varchar(40) NOT NULL,
    last_name           varchar(60) NOT NULL
);

CREATE TABLE team_members (
    team_id             int NOT NULL REFERENCES teams,
    worker_id           int NOT NULL REFERENCES workers,
    since               date NOT NULL,
    until               date,
    PRIMARY KEY (team_id, worker_id, since),
    CHECK (until IS NULL OR until >= since)
);

CREATE TABLE team_schedule (
    dock_id             int NOT NULL REFERENCES docks,
    work_date           date NOT NULL,
    shift               smallint NOT NULL CHECK (shift IN (1, 2)),
    team_id             int NOT NULL REFERENCES teams,
    PRIMARY KEY (dock_id, work_date, shift)
);

CREATE TABLE vehicles (
    id                  serial PRIMARY KEY,
    carrier_id          int NOT NULL REFERENCES organisations,
    plate               varchar(15) NOT NULL UNIQUE,
    cold                boolean NOT NULL DEFAULT false
);

CREATE TABLE drivers (
    id                  serial PRIMARY KEY,
    carrier_id          int NOT NULL REFERENCES organisations,
    full_name           varchar(100) NOT NULL,
    phone               varchar(20) NOT NULL
);

CREATE TABLE bookings (
    id                  serial PRIMARY KEY,
    number              varchar(20) NOT NULL UNIQUE,
    centre_id           int NOT NULL REFERENCES centres,
    carrier_id          int NOT NULL REFERENCES organisations,
    vehicle_id          int NOT NULL REFERENCES vehicles,
    driver_id           int NOT NULL REFERENCES drivers,
    dock_id             int NOT NULL REFERENCES docks,
    direction           varchar(10) NOT NULL CHECK (direction IN ('loading', 'unloading')),
    slot_start          timestamptz NOT NULL,
    slot_end            timestamptz NOT NULL,
    planned_minutes     smallint NOT NULL CHECK (planned_minutes > 0),
    status              varchar(20) NOT NULL DEFAULT 'planned' CHECK (status IN
                        ('planned','at_gate','in_yard','waiting_list','at_dock',
                         'in_progress','finished','exit','no_show','rejected','cancelled')),
    created_at          timestamptz NOT NULL DEFAULT now(),
    CHECK (slot_end > slot_start),

    CONSTRAINT ex_dock_no_overlap EXCLUDE USING gist (
        int4range(dock_id, dock_id, '[]') WITH =,
        tstzrange(slot_start, slot_end) WITH &&
    ) WHERE (status NOT IN ('waiting_list', 'no_show', 'rejected', 'cancelled'))
);
CREATE INDEX ix_bookings_day ON bookings (centre_id, slot_start);
CREATE INDEX ix_bookings_dock ON bookings (dock_id, slot_end);
CREATE INDEX ix_bookings_status ON bookings (status) WHERE status NOT IN ('exit', 'no_show');
CREATE INDEX ix_bookings_vehicle ON bookings (vehicle_id, slot_start);

CREATE TABLE cargo_lines (
    id                  serial PRIMARY KEY,
    booking_id          int NOT NULL REFERENCES bookings ON DELETE CASCADE,
    goods_id            int NOT NULL REFERENCES goods,
    pallet_type         varchar(4) NOT NULL REFERENCES pallet_types,
    pallet_count        smallint NOT NULL CHECK (pallet_count BETWEEN 1 AND 66)
);
CREATE INDEX ix_cargo_lines_booking ON cargo_lines (booking_id);

CREATE TABLE status_history (
    id                  bigserial PRIMARY KEY,
    booking_id          int NOT NULL REFERENCES bookings ON DELETE CASCADE,
    from_status         varchar(20),
    to_status           varchar(20) NOT NULL,
    changed_at          timestamptz NOT NULL,
    user_name           varchar(120),
    reason              varchar(200)
);
CREATE INDEX ix_status_history_booking ON status_history (booking_id);

CREATE TABLE delay_reports (
    id                  serial PRIMARY KEY,
    booking_id          int NOT NULL REFERENCES bookings ON DELETE CASCADE,
    reported_at         timestamptz NOT NULL,
    new_time            timestamptz NOT NULL,
    CHECK (new_time > reported_at)
);

CREATE TABLE camera_events (
    id                  bigserial PRIMARY KEY,
    camera_id           int NOT NULL REFERENCES cameras,
    kind                varchar(12) NOT NULL CHECK (kind IN ('entry','exit','docked','undocked')),
    plate_read          varchar(15) NOT NULL,
    confidence          numeric(3,2) NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    event_time          timestamptz NOT NULL,
    booking_id          int REFERENCES bookings,
    photo_url           varchar(300),
    UNIQUE (camera_id, kind, plate_read, event_time)
);
CREATE INDEX ix_camera_events_booking ON camera_events (booking_id, kind);

CREATE TABLE dock_operations (
    id                  serial PRIMARY KEY,
    booking_id          int NOT NULL UNIQUE REFERENCES bookings,
    team_id             int NOT NULL REFERENCES teams,
    start               timestamptz NOT NULL,
    finish              timestamptz,
    pallets_handled     smallint CHECK (pallets_handled BETWEEN 0 AND 66),
    damages             smallint NOT NULL DEFAULT 0 CHECK (damages >= 0),
    breakdown           boolean NOT NULL DEFAULT false,
    CHECK (finish IS NULL OR finish > start)
);
CREATE INDEX ix_dock_operations_team ON dock_operations (team_id, start);

CREATE TABLE downtimes (
    id                  serial PRIMARY KEY,
    operation_id        int NOT NULL REFERENCES dock_operations ON DELETE CASCADE,
    reason_code         varchar(20) NOT NULL REFERENCES downtime_reasons,
    since               timestamptz NOT NULL,
    until               timestamptz NOT NULL,
    CHECK (until > since)
);

CREATE TABLE penalties (
    id                  serial PRIMARY KEY,
    booking_id          int NOT NULL REFERENCES bookings,
    kind                varchar(12) NOT NULL CHECK (kind IN ('no_show', 'late')),
    charged_at          timestamptz NOT NULL,
    status              varchar(10) NOT NULL DEFAULT 'charged'
                             CHECK (status IN ('charged', 'cancelled', 'paid')),
    UNIQUE (booking_id, kind)
);

CREATE TABLE time_model (
    goods_id            int NOT NULL REFERENCES goods,
    direction           varchar(10) NOT NULL CHECK (direction IN ('loading', 'unloading')),
    pallet_type         varchar(4) NOT NULL REFERENCES pallet_types,
    min_per_pallet      numeric(5,2) NOT NULL CHECK (min_per_pallet > 0),
    sample_count        int NOT NULL CHECK (sample_count >= 0),
    recalculated_at     timestamptz NOT NULL,
    PRIMARY KEY (goods_id, direction, pallet_type)
);

CREATE TABLE document_model (
    country_code        char(2) PRIMARY KEY REFERENCES countries,
    doc_minutes         numeric(5,1) NOT NULL CHECK (doc_minutes >= 0),
    sample_count        int NOT NULL,
    recalculated_at     timestamptz NOT NULL
);

CREATE TABLE team_coefficients (
    team_id             int NOT NULL REFERENCES teams,
    month               date NOT NULL CHECK (extract(day FROM month) = 1),
    coefficient         numeric(4,2) NOT NULL CHECK (coefficient > 0),
    operation_count     int NOT NULL,
    PRIMARY KEY (team_id, month)
);

CREATE TABLE audit_log (
    id                  bigserial PRIMARY KEY,
    table_name          varchar(40) NOT NULL,
    operation           varchar(6) NOT NULL,
    user_name           varchar(120),
    changed_at          timestamptz NOT NULL DEFAULT now(),
    old_data            jsonb,
    new_data            jsonb
);
