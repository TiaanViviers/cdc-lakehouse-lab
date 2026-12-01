#!/usr/bin/env bash
# Run as root only in the leased, disconnected lab guest.
set -euo pipefail
umask 077
media=${1:?read-only media path required}
here=$(dirname "$(realpath "$0")")
test "$(id -u)" = 0
for nic in /sys/class/net/*; do test ! -e "$nic/device"; done
test -z "$(ip -4 route show default)$(ip -6 route show default)"
test "$(nproc)" = 2
test "$(awk '/MemTotal/ {print $2}' /proc/meminfo)" -le 2097152
test "$(findmnt -n -o OPTIONS --mountpoint "$media" | cut -d, -f1)" = ro
test "$(python3 -V)" = 'Python 3.12.3'
(cd "$media" && sha256sum -c "$here/SHA256SUMS" && sha256sum -c OCI-SHA256SUMS)

d() { timeout -k 2s 12s docker --host unix:///var/run/docker.sock "$@"; }
project=dl31-$(openssl rand -hex 4)
bridge=$project
work=$(mktemp -d "/var/tmp/$project.XXXXXX")
label=cdc.artifact-probe=$project
net= pg= carrier= volume= client_started=
rules=()
rule() {
    local action=$1 fw=$2 chain=$3
    if [[ $chain == INPUT ]]; then "$fw" -w 2 "$action" INPUT -i "$bridge" -j DROP
    else "$fw" -w 2 "$action" DOCKER-USER -i "$bridge" ! -o "$bridge" -j DROP; fi
}
stop_client() {
    local state
    [[ -n $client_started ]] || return 0
    state=$(timeout -k 2s 5s systemctl show -p LoadState --value "$project.service") || return 1
    [[ $state == not-found ]] || timeout -k 2s 8s systemctl stop "$project.service"
}
dispose() {
    local rc=$? fw chain containers networks volumes
    trap - EXIT
    set +e
    if ! (
        stop_client &&
        { [[ -z $carrier ]] || d rm -fv "$carrier"; } &&
        { [[ -z $pg ]] || d rm -fv "$pg"; } &&
        { [[ -z $volume ]] || d volume rm "$volume"; } &&
        { [[ -z $net ]] || d network rm "$net"; } &&
        containers=$(d ps -aq --filter "label=$label") &&
        networks=$(d network ls -q --filter "label=$label") &&
        volumes=$(d volume ls -q --filter "label=$label") &&
        [[ -z $containers$networks$volumes ]] &&
        { ! mountpoint -q "$work/data" || umount "$work/data"; }
    ); then
        echo "STOP: cleanup unverified for $project; retain protections and power off guest" >&2
        exit 1
    fi
    for item in "${rules[@]}"; do
        read -r fw chain <<< "$item"
        rule -D "$fw" "$chain" || exit 1
    done
    rm -rf -- "$work" || exit 1
    echo "Disposable probe cleanup passed"
    exit "$rc"
}
trap dispose EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
echo "Probe $project UTC $(date -u +%FT%TZ), $(python3 -V)"
echo 'Bounds: guest 2 vCPU/2 GiB; PostgreSQL 0.75 CPU/384 MiB/64 PIDs/8 connections/192 MiB PGDATA; client 0.75 CPU/384 MiB/64 tasks/1 thread/2 scanner connections/128 MB DuckDB/8 MiB data; carrier 0.1 CPU/32 MiB/16 PIDs'
echo 'Bounds: preflight 75s, image loads 90s each, client 75s/CLI 25s/PG connect 3s/statement 5s/lock 3s; Docker 12s, health 30 polls, no probe retries; PG logs 1 MiB x 2'
uname -r
d version --format 'Docker Engine {{.Server.Version}}'
df -h / /run
test "$(df -Pm /var/tmp | awk 'NR==2 {print $4}')" -ge 1024
for archive in source probe; do
    timeout -k 2s 90s docker --host unix:///var/run/docker.sock load -i "$media/$archive.tar"
done
index=cd0e9518bda5f2ea667ff84d22795d089720c883f288e215d97ce57437e8ef37
member=d755a91aff87574a57060f86ecc0d55f83ccb51ceec6ec6f904c1210d018d998
for digest in "$index" "$member"; do
    timeout -k 2s 15s tar -xOf "$media/source.tar" "blobs/sha256/$digest" |
        sha256sum -c <(printf '%s  -\n' "$digest")
done
source_image=docker.io/library/postgres@sha256:$index
source_id=$(d image inspect --platform linux/amd64 -f '{{.Os}}/{{.Architecture}} {{.Id}}' "$source_image")
echo "$source_image $source_id (verified archive member sha256:$member)"
case "$source_id" in
    "linux/amd64 sha256:$index"|"linux/amd64 sha256:$member") ;;
    *) echo "STOP: unexpected PostgreSQL image identity" >&2; exit 1 ;;
esac
probe_image=public.ecr.aws/supabase/postgres-meta:v0.96.6

chmod 0755 "$work"
mkdir -m 0755 "$work"/{extensions,wrong,tampered,wheel,data}
mount -t tmpfs -o size=8m,uid=65534,gid=65534,mode=0700,nodev,nosuid,noexec tmpfs "$work/data"
python3 -m zipfile -e "$media/duckdb_cli-linux-amd64.zip" "$work"
chmod 0755 "$work/duckdb"
python3 -m zipfile -e "$media"/duckdb-1.5.6-*.whl "$work/wheel"
chmod -R a+rX "$work/wheel"
for ext in ducklake postgres_scanner httpfs; do
    gzip -dc "$media/$ext.duckdb_extension.gz" > "$work/extensions/$ext.duckdb_extension"
done
gzip -dc "$media/wrong-ducklake.duckdb_extension.gz" > "$work/wrong/ducklake.duckdb_extension"
# Flip a signature byte while leaving the compatibility metadata intact.
python3 - "$work" <<'PY'
from pathlib import Path
import sys
root = Path(sys.argv[1])
ext = bytearray((root / "extensions/ducklake.duckdb_extension").read_bytes())
ext[-1] ^= 1
(root / "tampered/ducklake.duckdb_extension").write_bytes(ext)
PY
chmod a+r "$work"/{extensions,wrong,tampered}/*
install -d -m 0700 "$work/bootstrap"
openssl rand -hex 24 > "$work/bootstrap/admin"
for role in writer reader; do
    openssl rand -hex 24 > "$work/$role"
done
chown 65534:65534 "$work"/{writer,reader}
# Only the PostgreSQL container receives the file as a bind mount.
chmod 0444 "$work/bootstrap/admin"

net=$(d network create --internal --ipv6 --label "$label" \
    --opt "com.docker.network.bridge.name=$bridge" "$project")
for fw in iptables ip6tables; do
    for chain in INPUT DOCKER-USER; do
        rule -I "$fw" "$chain"
        rules+=("$fw $chain")
    done
done
timeout -k 2s 75s python3 -u "$here/../../../scripts/isolation/preflight.py" --network "$net"

volume=$(d volume create --label "$label" --opt type=tmpfs --opt device=tmpfs \
    --opt o=size=192m,nosuid,nodev "$project-pg")
pg=$(d run -d --pull=never --name "$project-db" --label "$label" --network "$net" \
    --memory 384m --cpus 0.75 --pids-limit 64 --read-only \
    --tmpfs /var/run/postgresql:size=8m --tmpfs /tmp:size=8m \
    --log-driver json-file --log-opt max-size=1m --log-opt max-file=2 \
    --mount "type=volume,src=$volume,dst=/var/lib/postgresql/data" \
    --mount "type=bind,src=$work/bootstrap/admin,dst=/run/admin,readonly" \
    -e POSTGRES_PASSWORD_FILE=/run/admin -e POSTGRES_DB=smoke \
    -e "POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256 --wal-segsize=8" \
    --health-cmd 'pg_isready -h 127.0.0.1 -d smoke -U postgres -t 1' \
    --health-interval 1s --health-timeout 2s --health-retries 30 \
    --platform linux/amd64 "$source_image" -c max_connections=8 -c shared_buffers=32MB -c work_mem=1MB \
    -c max_wal_senders=0 -c max_replication_slots=0 -c max_worker_processes=2 -c max_parallel_workers=0 -c max_wal_size=32MB -c min_wal_size=16MB)
for attempt in $(seq 30); do
    status=$(d inspect -f '{{.State.Health.Status}}' "$pg")
    [[ $status != healthy ]] || break
    sleep 1
done
if [[ $status != healthy ]]; then
    d logs --tail 30 "$pg"
    exit 1
fi
admin() { d exec -i "$pg" psql -X -v ON_ERROR_STOP=1 -U postgres -d smoke "$@"; }
admin <<SQL
CREATE ROLE smoke_writer LOGIN PASSWORD '$(<"$work/writer")';
CREATE ROLE smoke_reader LOGIN PASSWORD '$(<"$work/reader")';
REVOKE ALL ON DATABASE smoke FROM PUBLIC;
GRANT CONNECT ON DATABASE smoke TO smoke_writer, smoke_reader;
CREATE SCHEMA artifact_meta AUTHORIZATION smoke_writer;
GRANT USAGE ON SCHEMA artifact_meta TO smoke_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE smoke_writer IN SCHEMA artifact_meta
    GRANT SELECT ON TABLES TO smoke_reader;
ALTER ROLE smoke_writer SET statement_timeout = '5s';
ALTER ROLE smoke_reader SET statement_timeout = '5s';
SQL

carrier=$(d run -d --pull=never --name "$project-client" --label "$label" --network "$net" \
    --memory 32m --cpus 0.1 --pids-limit 16 --read-only --cap-drop ALL --log-driver none \
    --entrypoint sleep "$probe_image" 100)
for id in "$pg" "$carrier"; do
    test -z "$(d port "$id")"
    test "$(d inspect -f '{{len .NetworkSettings.Networks}} {{range .NetworkSettings.Networks}}{{.NetworkID}}{{end}}' "$id")" = "1 $net"
done
pid=$(d inspect -f '{{.State.Pid}}' "$carrier")
ip=$(d inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$pg")
test "$pid" -gt 1
test -n "$ip"
cp "$here/smoke.py" "$work/smoke.py"
chmod 0444 "$work/smoke.py"
test -s "$work/bootstrap/admin"
client_started=1
systemd-run --quiet --wait --pipe --collect --unit="$project" --working-directory="$work" \
    -p RuntimeMaxSec=75 -p TimeoutStopSec=3 -p MemoryMax=384M -p CPUQuota=75% -p TasksMax=64 -p LimitCORE=0 \
    nsenter -t "$pid" -n -S 65534 -G 65534 env -i HOME="$work" PYTHONPATH="$work/wheel" \
    PATH=/usr/bin:/bin python3 -X faulthandler -B -u "$work/smoke.py" "$ip" "$work/writer" "$work/reader" \
    "$work/bootstrap/admin" </dev/null

observed=$(admin -At <<'SQL'
SELECT current_setting('server_version_num'), current_database(), current_setting('max_connections');
SELECT extname FROM pg_extension ORDER BY 1;
SELECT key, value FROM artifact_meta.ducklake_metadata WHERE key IN ('version', 'data_path') ORDER BY 1;
SELECT count(*) FROM artifact_meta.ducklake_data_file;
SQL
)
printf '%s\n' "$observed"
test "$observed" = "$(printf '160016|smoke|8\nplpgsql\ndata_path|%s/data/\nversion|1.0\n1' "$work")"
find "$work/data" -type f -name '*.parquet' -printf 'Physical Parquet %s bytes\n'
d stats --no-stream --format '{{.Name}} cpu={{.CPUPerc}} memory={{.MemUsage}} pids={{.PIDs}}' "$pg" "$carrier"
echo 'PASS: staged DuckDB and stock PostgreSQL DuckLake format 1.0 smoke'
