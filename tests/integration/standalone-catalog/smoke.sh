# Sourced by scripts/lake/run.sh after bootstrap.
catalog_python writer smoke.py seed

expected=$'17,catalog-smoke,2600\n23,sentinel,-105'
check_read() {
    local observed report
    observed=$(printf 'SELECT * FROM lake.catalog_probe.payload ORDER BY id;\n' | catalog_cli reader)
    [[ $observed == "$expected" ]]
    printf 'Independent CLI exact rows\n%s\n' "$observed"
    report=$(catalog_python reader smoke.py read)
    printf '%s
' "$report"
    file_observation=$(sed -n '/^Cold Python /p' <<<"$report")
    [[ -n $file_observation ]]
}

observe_pg() {
    pg_admin -At <<'SQL'
SELECT current_setting('server_version_num'), current_database(),
       (SELECT system_identifier FROM pg_control_system()),
       (SELECT oid FROM pg_database WHERE datname = current_database());
SELECT extname FROM pg_extension ORDER BY 1;
SELECT slot_name FROM pg_replication_slots;
SELECT pubname FROM pg_publication;
SELECT catalog_id, data_root, ready FROM lake_control.dataset;
SELECT key, value FROM lake_meta.ducklake_metadata WHERE key IN ('version', 'data_path') ORDER BY 1;
SELECT nspname, pg_get_userbyid(nspowner) FROM pg_namespace
WHERE nspname IN ('lake_control','lake_meta') ORDER BY 1;
SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolconnlimit
FROM pg_roles WHERE rolname IN ('lake_writer','lake_reader') ORDER BY 1;
SELECT snapshot_id FROM lake_meta.ducklake_snapshot ORDER BY 1;
SELECT path, file_size_bytes FROM lake_meta.ducklake_data_file ORDER BY path;
SQL
}

check_read
first_file_observation=$file_observation
[[ $(pg_admin -Atc "SELECT current_setting('server_version_num'),
                            (SELECT string_agg(extname, ',' ORDER BY extname) FROM pg_extension),
                            (SELECT count(*) FROM pg_replication_slots),
                            (SELECT count(*) FROM pg_publication),
                            (SELECT count(*) FROM lake_meta.ducklake_data_file)") == '160016|plpgsql|0|0|1' ]]
before=$(observe_pg)
printf '%s\n' "$before"

catalog_bootstrap
[[ $(observe_pg) == "$before" ]]
echo 'Repeated bootstrap preserved identity, role and snapshot metadata'

deny() {
    local control=$1 expected=$2 output
    if output=$(printf "SELECT 'unexpected-query-execution';\n" | client reader cli "$control" 2>&1); then
        die "accepted negative control: $control"
    fi
    [[ $output == *"$expected"* && $output != *unexpected-query-execution* ]] || {
        printf '%s\n' "$output" >&2
        die "unexpected failure for control $control"
    }
    printf 'Control %s rejected with %s\n' "$control" "$expected"
}
deny password 'password authentication failed'
deny s3 '403'
deny id 'Catalog identity or readiness mismatch'
deny root 'Catalog data root mismatch'
catalog_python writer smoke.py mismatch-object
deny none 'Object store catalog identity mismatch'
catalog_python writer smoke.py restore-object
# With the external identity still correct, change the stored DuckLake root.
# The fixture is disposable and quiescent for this deliberate corruption.
pg_admin -c "UPDATE lake_meta.ducklake_metadata SET value = 's3://lab-s3-denial/' WHERE key = 'data_path'"
deny none 'DuckLake format or data root mismatch'
pg_admin -c "UPDATE lake_meta.ducklake_metadata SET value = 's3://lab-ducklake/' WHERE key = 'data_path'"

catalog_replace
check_read
[[ $file_observation == "$first_file_observation" ]]
[[ $(observe_pg) == "$before" ]]
echo 'New service containers preserved stock server identity, roles, format, root, snapshots and file metadata'
