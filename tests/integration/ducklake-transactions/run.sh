#!/usr/bin/env bash
# Trusted scenario sourced by the standalone catalog runner.
tx_base=$(pg_admin -Atc 'SELECT max(snapshot_id) FROM lake_meta.ducklake_snapshot')
[[ $tx_base =~ ^[0-9]+$ ]] || die 'invalid starting DuckLake snapshot'
printf 'Transaction probe base snapshot=%s\n' "$tx_base"

tx_client() {
    local role=$1 mode=$2
    shift 2
    catalog_python "$role" scenario.py "$mode" "$tx_base" "$@"
}

tx_visibility() {
    local phase=$1 held_pid writer_pid failed=0
    tx_client reader visibility "$phase" reader &
    held_pid=$!
    tx_client writer visibility "$phase" writer &
    writer_pid=$!
    # Wait for Compose to release the writer slot before opening a cold reader.
    if wait "$writer_pid"; then
        tx_client reader visibility "$phase" fresh || failed=1
    else
        failed=1
    fi
    wait "$held_pid" || failed=1
    ((failed == 0)) || die "transaction visibility failed: $phase"
}

tx_writers() {
    local phase=$1 a_pid b_pid failed=0
    tx_client writer writers "$phase" a &
    a_pid=$!
    tx_client writer writers "$phase" b &
    b_pid=$!
    wait "$a_pid" || failed=1
    wait "$b_pid" || failed=1
    ((failed == 0)) || die "concurrent writer trial failed: $phase"
}

tx_client writer seed
tx_visibility commit
tx_visibility rollback
catalog_sample
tx_writers disjoint
tx_writers conflict
catalog_sample
tx_client reader denied-catalog
tx_client reader permissions
tx_client reader history
pg_admin -At <<SQL
SELECT snapshot_id, commit_message FROM lake_meta.ducklake_snapshot_changes
WHERE snapshot_id > $tx_base ORDER BY snapshot_id;
SQL
