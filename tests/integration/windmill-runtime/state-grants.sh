# Sourced after the pinned server's migrations, before admitting the worker.
state_query 'REVOKE ALL ON public._sqlx_migrations FROM windmill_user, windmill_admin;
    GRANT SELECT ON public._sqlx_migrations TO windmill_admin'
[[ $(state_login server -d windmill -c "SELECT session_user, current_user,
    pg_get_userbyid(datdba), has_schema_privilege(current_user, 'public', 'CREATE')
    FROM pg_database WHERE datname=current_database()") == 'wm41_server|wm41_server|wm41_server|t' ]]
[[ $(state_login worker -d windmill -c "SELECT session_user, current_user,
    pg_has_role(session_user, 'windmill_admin', 'SET'),
    has_table_privilege(current_user, 'public.v2_job_queue', 'SELECT') AND
    has_table_privilege(current_user, 'public.v2_job_queue', 'UPDATE'),
    has_table_privilege(current_user, 'public._sqlx_migrations', 'SELECT'),
    has_table_privilege(current_user, 'public._sqlx_migrations', 'UPDATE')
    ") == 'wm41_worker|windmill_admin|t|t|t|f' ]]
role_attributes=$(state_query "
    SELECT count(*) = 2 AND bool_and(rolcanlogin AND NOT rolsuper AND NOT rolcreaterole
        AND NOT rolcreatedb AND NOT rolreplication AND NOT rolbypassrls)
    FROM pg_roles WHERE rolname IN ('wm41_server', 'wm41_worker')")
[[ $role_attributes == t ]]
for identity in server worker; do
    if state_login "$identity" -d windmill -c 'SELECT 1 FROM pg_catalog.pg_authid LIMIT 1' >"$work/role-control" 2>&1; then
        die "$identity can read cluster authentication data"
    fi
    grep -q '42501' "$work/role-control"
    if state_login "$identity" -d postgres -c 'SELECT 1' >"$work/role-control" 2>&1; then
        die "$identity can connect to the unrelated postgres database"
    fi
    grep -Fq 'permission denied for database "postgres"' "$work/role-control" ||
        die "$identity unrelated-database control failed for an unexpected reason"
done
for operation in 'CREATE TABLE public.wm41_ddl_control(id integer)' \
    'UPDATE public._sqlx_migrations SET success=false WHERE false' 'SET ROLE postgres'; do
    if state_login worker -d windmill -c "BEGIN; $operation; ROLLBACK;" >"$work/role-control" 2>&1; then
        die "worker unexpectedly permitted $operation"
    fi
    grep -q '42501' "$work/role-control"
done
echo 'State role controls: separate TCP logins, server owns migrations, worker reads migration receipts and can read/update the queue.'
echo 'State role denials: both logins denied cluster auth data (42501) and CONNECT to postgres; worker denied schema DDL, migration writes and SET ROLE postgres (42501).'
