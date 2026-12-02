-- Windmill Community 1.883.0. Run on the fresh dedicated state database.
-- The database owner runs Windmill's server-side migrations. Its worker has
-- application grants without database or schema ownership.
CREATE ROLE windmill_user NOLOGIN;
CREATE ROLE windmill_admin NOLOGIN BYPASSRLS;
GRANT windmill_user TO windmill_admin;

CREATE ROLE wm41_server LOGIN CONNECTION LIMIT 10 PASSWORD :'server_password';
CREATE ROLE wm41_worker LOGIN CONNECTION LIMIT 8 PASSWORD :'worker_password';
GRANT windmill_admin TO wm41_server, wm41_worker;
ALTER DATABASE windmill OWNER TO wm41_server;
REVOKE CONNECT, TEMPORARY ON DATABASE windmill FROM PUBLIC;
REVOKE CONNECT, TEMPORARY ON DATABASE postgres, template1 FROM PUBLIC;
GRANT CONNECT ON DATABASE windmill TO wm41_worker;
GRANT USAGE ON SCHEMA public TO windmill_user, windmill_admin;
ALTER ROLE wm41_worker IN DATABASE windmill SET role TO 'windmill_admin';
