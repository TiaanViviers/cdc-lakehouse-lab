-- Inputs arrive on the local peer-authenticated psql session via stdin.
BEGIN;
SET LOCAL log_min_error_statement = panic;
REVOKE ALL ON DATABASE lake_catalog FROM PUBLIC;
REVOKE ALL ON DATABASE postgres FROM PUBLIC;
REVOKE ALL ON DATABASE template1 FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;

CREATE ROLE lake_writer LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION
    CONNECTION LIMIT 4 PASSWORD :'writer_password';
CREATE ROLE lake_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION
    CONNECTION LIMIT 4 PASSWORD :'reader_password';
GRANT CONNECT ON DATABASE lake_catalog TO lake_writer, lake_reader;
ALTER ROLE lake_writer SET statement_timeout = '5s';
ALTER ROLE lake_reader SET statement_timeout = '5s';
ALTER ROLE lake_writer SET lock_timeout = '3s';
ALTER ROLE lake_reader SET lock_timeout = '3s';

CREATE SCHEMA lake_meta AUTHORIZATION lake_writer;
GRANT USAGE ON SCHEMA lake_meta TO lake_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE lake_writer IN SCHEMA lake_meta
    GRANT SELECT ON TABLES TO lake_reader;

CREATE SCHEMA lake_control;
CREATE TABLE lake_control.dataset (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    catalog_id uuid NOT NULL,
    data_root text NOT NULL CHECK (data_root = 's3://lab-ducklake/'),
    ready boolean NOT NULL DEFAULT false
);
INSERT INTO lake_control.dataset (catalog_id, data_root)
VALUES (:'catalog_id', 's3://lab-ducklake/');
GRANT USAGE ON SCHEMA lake_control TO lake_reader, lake_writer;
GRANT SELECT ON lake_control.dataset TO lake_reader, lake_writer;
COMMIT;
