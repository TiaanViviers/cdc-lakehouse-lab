#!/usr/bin/env bash
# Trusted scenario sourced only by the standalone catalog runner in its fresh guest/project.
[[ ${project:-} =~ ^dl34-[a-f0-9]{6}$ && -n ${LAKE_CATALOG_ID:-} && -n ${LAKE_OBJECTS_ID:-} ]] ||
    die 'maintenance requires a disposable catalog runner project'
[[ $(pg_admin -Atc 'SELECT array_agg(snapshot_id ORDER BY snapshot_id) FROM lake_meta.ducklake_snapshot') == '{0}' ]] ||
    die 'maintenance requires freshly bootstrapped metadata'
[[ $(pg_admin -Atc 'SELECT catalog_id FROM lake_control.dataset') == "$(<"$state/catalog-id")" ]] ||
    die 'maintenance catalog identity mismatch'

echo 'Maintenance bounds: 32 snapshots and 32 keys, 32 KiB per Parquet, 256 KiB for each backup half, 12s barriers, 15s per dump/restore, 60s per fault recovery and one writer replay. No HTTP retries and one DuckLake metadata attempt in probe clients.'
maintenance_scenario=$CATALOG_SCENARIO_DIR
export CATALOG_SCENARIO_DIR="$CATALOG_REPO_DIR/tests/integration/bronze-loader"
BRONZE_TRIAL=${MAINTENANCE_BRONZE_TRIAL:-replay} source "$CATALOG_SCENARIO_DIR/run.sh"
export CATALOG_SCENARIO_DIR="$maintenance_scenario"

mclient() { catalog_python "$1" scenario.py "${@:2}"; }

mfield() {
    python3 - "$work/$1.log" "$2" "$3" <<'PY'
import json
import sys

path, event, field = sys.argv[1:]
with open(path) as log:
    records = [json.loads(line[len("Maintenance "):]) for line in log if line.startswith("Maintenance ")]
[value] = [record[field] for record in records if record["event"] == event]
print(json.dumps(value, separators=(",", ":")) if isinstance(value, (list, dict)) else value)
PY
}

mcatalog() {
    # Canonical table fingerprints ignore physical row order. The experiment
    # runs on the bounded fixture and excludes unrelated PostgreSQL catalogs.
    pg_admin -At <<'SQL'
SET statement_timeout = '5s';
SELECT format(
    'SELECT %L, count(*), md5(coalesce(string_agg(to_jsonb(t)::text, chr(10) ORDER BY to_jsonb(t)::text COLLATE "C"), %L)) FROM %I.%I t;',
    schemaname || '.' || tablename, '', schemaname, tablename)
FROM pg_tables WHERE schemaname IN ('lake_meta', 'lake_control') ORDER BY schemaname, tablename
\gexec
SQL
}

mcheckpoint() {
    local phase=$1
    mclient reader inspect "$phase" "${expired_cut:-}" | tee "$work/$phase.log"
    if [[ $phase != inline ]]; then
        [[ $(mfield inline inventory bronze_sha256) == "$(mfield "$phase" inventory bronze_sha256)" ]] ||
            die "Bronze object bytes changed during $phase"
    fi
    mcatalog >"$work/catalog-$phase"
    printf 'Maintenance catalog state phase=%s tables=%s sha256=%s\n' \
        "$phase" "$(wc -l <"$work/catalog-$phase")" "$(sha256sum <"$work/catalog-$phase" | cut -d' ' -f1)"
    awk -F '|' '/ducklake_(snapshot|data_file|delete_file|inlined_data_tables|files_scheduled_for_deletion)\||\.dataset\|/ || /\.ducklake_inlined_data_.*\|/' \
        "$work/catalog-$phase"
    catalog_sample
}

mwait() {
    local path="$CATALOG_COORD_DIR/$1" deadline=$((SECONDS + 12))
    until [[ -f $path ]]; do
        ((SECONDS < deadline)) || die "maintenance barrier timed out: $1"
        sleep 0.05
    done
}

mkill() {
    local cid=$1 service=$2
    [[ $(docker_local inspect -f '{{index .Config.Labels "com.docker.compose.project"}} {{index .Config.Labels "com.docker.compose.service"}} {{.State.Running}}' "$cid") == "$project $service true" ]] ||
        die "unexpected fault target: $service"
    docker_local kill --signal KILL "$cid" >/dev/null
    if [[ $service != lake-client ]]; then
        [[ $(docker_local inspect -f '{{.State.ExitCode}} {{.State.OOMKilled}}' "$cid") == '137 false' ]] ||
            die "unverified SIGKILL exit for $service"
    fi
    printf 'Maintenance fault cut=%s signal=SIGKILL utc=%s container=%s\n' \
        "$service" "$(date -u +%FT%T.%NZ)" "$cid"
}

mrecovered() {
    local phase=$1 start=$2 before=$3 elapsed
    mcheckpoint "$phase"
    [[ $(mfield "$before" inventory object_sha256) == "$(mfield "$phase" inventory object_sha256)" ]] ||
        die "object bytes changed during $phase"
    if [[ $phase != writer-recovered ]]; then
        cmp "$work/catalog-$before" "$work/catalog-$phase"
    fi
    elapsed=$((SECONDS - start))
    ((elapsed < 60)) || die "$phase exceeded 60s recovery deadline"
    printf 'Maintenance recovery phase=%s elapsed_seconds=%s\n' "$phase" "$elapsed"
}

mclient writer initialize
mcheckpoint inline
[[ $(awk -F '|' '$1 ~ /\.ducklake_inlined_data_[0-9]/ {sum += $2} END {print sum+0}' "$work/catalog-inline") == 2 ]] ||
    die 'expected exactly two inline PostgreSQL rows'
mclient writer flush
mcheckpoint flushed
[[ $(awk -F '|' '$1 ~ /\.ducklake_inlined_data_[0-9]/ {sum += $2} END {print sum+0}' "$work/catalog-flushed") == 0 ]] ||
    die 'flush left inline PostgreSQL rows'
mclient writer small
mcheckpoint small-files
mclient writer compact
mcheckpoint compact
mclient writer expirable
expired_cut=$(pg_admin -Atc "
    SELECT snapshot_id FROM lake_meta.ducklake_snapshot_changes
    WHERE author = 'issue-72' AND commit_message = 'expire-only'")
[[ $expired_cut =~ ^[0-9]+$ ]]
mcheckpoint expirable
mclient writer expire
mcheckpoint expired
[[ $(mfield expirable inventory object_sha256) == "$(mfield expired inventory object_sha256)" ]] ||
    die 'expiration changed object bytes before cleanup'
mclient writer cleanup
mcheckpoint cleaned
[[ $(mfield expired inventory reachable_sha256) == "$(mfield cleaned inventory reachable_sha256)" ]] ||
    die 'cleanup changed reachable object bytes'

# Catalog unavailable before a cold attach. Its object endpoint must still return the marker.
fault_start=$SECONDS
mkill "$(compose ps -q lake-catalog)" lake-catalog
mclient reader catalog-fault
start_services fresh lake-catalog
mrecovered catalog-recovered "$fault_start" cleaned
compose logs --no-color --tail 16 lake-catalog | awk '/interrupted|automatic recovery|redo|ready to accept connections/'

# The cold reader attaches and samples metadata before losing the S3 endpoint.
mclient reader storage-fault &
fault_client=$!
mwait storage-attached
fault_start=$SECONDS
mkill "$(compose ps -q object-store)" object-store
touch "$CATALOG_COORD_DIR/storage-down"
wait "$fault_client"
start_services preserved object-store
mrecovered storage-recovered "$fault_start" catalog-recovered

# Kill the one writer after it reads its uncommitted values and before any COMMIT.
mclient writer writer-fault &
fault_client=$!
mwait writer-staged
fault_start=$SECONDS
writer_cid=$(docker_local ps --no-trunc -q \
    --filter "label=com.docker.compose.project=$project" \
    --filter 'label=com.docker.compose.service=lake-client')
[[ $writer_cid =~ ^[a-f0-9]{64}$ ]] || die 'expected exactly one active writer'
docker_local exec "$writer_cid" sh -ec '
    cd /sys/fs/cgroup
    printf "Writer before SIGKILL memory.peak "; cat memory.peak
    cat cpu.stat memory.events
    awk "\$1 == \"oom\" || \$1 == \"oom_kill\" {if (\$2 != 0) exit 1}" memory.events
'
mkill "$writer_cid" lake-client
writer_rc=0
wait "$fault_client" || writer_rc=$?
[[ $writer_rc == 137 ]] || die "writer fault exit $writer_rc, expected 137"
echo 'Maintenance writer exit=137'
mcheckpoint writer-absent
cmp "$work/catalog-storage-recovered" "$work/catalog-writer-absent"
[[ $(mfield storage-recovered inventory object_sha256) == "$(mfield writer-absent inventory object_sha256)" ]] ||
    die 'pre-commit writer loss changed object bytes'
mclient writer writer-replay
mrecovered writer-recovered "$fault_start" writer-absent

# Quiescent cut. Back up the catalog schemas and referenced object bytes before
# admitting a later write. The object backup process holds only its existing
# client slot and stores the detached copy in its bounded /tmp.
mcheckpoint before-backup
backup_tip=$(pg_admin -Atc 'SELECT max(snapshot_id) FROM lake_meta.ducklake_snapshot')
backup="$work/catalog.dump"
(
    ulimit -f 256
    compose exec -T --user postgres lake-catalog timeout -k 2s 15s \
        pg_dump -w -U postgres -d lake_catalog --format=custom --lock-wait-timeout=3s \
        --schema=lake_meta --schema=lake_control >"$backup"
)
backup_bytes=$(stat -c %s "$backup")
((backup_bytes > 0 && backup_bytes <= 262144)) || die 'catalog archive size boundary'
backup_sha=$(sha256sum <"$backup" | cut -d' ' -f1)
compose exec -T --user postgres lake-catalog timeout -k 2s 15s pg_restore --list \
    <"$backup" >"$work/catalog.toc"
[[ -s $work/catalog.toc ]]
mclient writer backup-objects >"$work/object-backup.log" &
backup_client=$!
mwait object-backup-ready
object_sha=$(mfield object-backup object-backup object_sha256)
[[ $object_sha == "$(mfield before-backup inventory object_sha256)" &&
   $backup_tip == "$(mfield object-backup object-backup snapshot)" &&
   $(<"$state/catalog-id") == "$(mfield object-backup object-backup catalog)" ]] ||
    die 'catalog and object backup pair mismatch'
printf 'Maintenance backup pair catalog=%s snapshot=%s catalog_bytes=%s catalog_sha256=%s object_sha256=%s\n' \
    "$(<"$state/catalog-id")" "$backup_tip" "$backup_bytes" "$backup_sha" "$object_sha"

mclient writer advance
restore_start=$SECONDS
touch "$CATALOG_COORD_DIR/restore-objects"
wait "$backup_client"
cat "$work/object-backup.log"
[[ $object_sha == "$(mfield object-backup object-restore object_sha256)" ]]
mclient reader mismatch "$backup_tip" | tee "$work/mismatch.log"
[[ $object_sha == "$(mfield mismatch mismatched-pair object_sha256)" ]]
[[ $backup_sha == "$(sha256sum <"$backup" | cut -d' ' -f1)" ]]
# No client is left running. The two schemas belong exclusively to this
# project's disposable PostgreSQL service. Rebuild them from the archive.
pg_admin -c 'DROP SCHEMA lake_control, lake_meta CASCADE'
mclient reader schemas-missing
compose exec -T --user postgres lake-catalog timeout -k 2s 15s \
    pg_restore -w -U postgres -d lake_catalog --single-transaction --exit-on-error <"$backup"
mrecovered restored "$restore_start" before-backup
echo 'DuckLake maintenance, matched restore and bounded interruption checks passed'
