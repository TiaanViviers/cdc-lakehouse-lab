#!/usr/bin/env bash
# Phase 4 owns this disposable project. It reuses the Phase 3 services and clients.
set -Eeuo pipefail
trap 'printf "Phase 4 runner failed at %s:%s\n" "${BASH_SOURCE[0]}" "$LINENO" >&2' ERR
umask 077
export LC_ALL=C COMPOSE_PROGRESS=plain

media=$(realpath "${1:?read-only media mount required}")
cd "$(dirname "$(realpath "$0")")/../.."
suite=tests/integration/windmill-runtime
repo=$PWD
project=wm41-$(openssl rand -hex 3)
docker_local() { timeout -k 3s 195s docker --host unix:///var/run/docker.sock "$@"; }
compose() {
    docker_local compose --env-file /dev/null -p "$project" \
        -f compose.storage.yaml -f compose.catalog.yaml -f compose.windmill.yaml \
        --profile storage --profile catalog --profile windmill "$@"
}
die() { printf 'STOP: %s\n' "$*" >&2; exit 1; }
require_free_space() {
    local free
    free=$(df -Pk /var/lib/cdc41/docker | awk 'NR==2{print $4}')
    ((free >= 3145728)) || die "less than 3 GiB in the guest Docker filesystem"
    echo "Guest Docker filesystem free KiB=$free"
}
verify_image() {
    local archive=$1 image=$2 member=$3 index=${2##*@sha256:} digest
    for digest in "$index" "$member"; do
        timeout -k 2s 35s tar -xOf "$media/$archive.tar" "blobs/sha256/$digest" |
            sha256sum -c <(printf '%s  -\n' "$digest")
    done
    timeout -k 3s 360s docker --host unix:///var/run/docker.sock load -i "$media/$archive.tar"
    [[ $(docker_local image inspect --platform linux/amd64 -f '{{.Os}}/{{.Architecture}} {{.Id}}' "$image") == "linux/amd64 sha256:$member" ]]
    require_free_space
}

[[ $EUID == 0 && $(systemd-detect-virt --vm) =~ ^(kvm|qemu)$ ]] ||
    die "requires the disposable KVM guest"
mem_kib=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)
[[ $(nproc) == 6 && $mem_kib -le 5242880 && $mem_kib -ge 4980736 ]] ||
    die "requires the approved 6 vCPU / 5120 MiB envelope"
[[ $(blockdev --getsize64 /dev/vda) == 21474836480 && $(wc -l </proc/swaps) == 1 ]] ||
    die "requires a 20 GiB disposable disk and zero swap"
[[ $(ls /sys/class/net | sort | tr '\n' ' ') == 'docker0 lo ' &&
    -z $(ip -4 route show default) && -z $(ip -6 route show default) ]] ||
    die "requires a fresh disconnected guest"
[[ $(findmnt -n -o OPTIONS --mountpoint "$media") =~ (^|,)ro(,|$) ]]
[[ $(docker_local info -f '{{.DockerRootDir}} {{.CgroupVersion}} {{.FirewallBackend.Driver}}') == '/var/lib/cdc41/docker 2 iptables' ]]
[[ -z $(docker_local ps -aq) && -z $(docker_local volume ls -q) && -z $(docker_local image ls -q) ]]
network_baseline=$(docker_local network ls --no-trunc -q | sort)
echo "Phase 4 isolated guest ABI $(uname -r), MemTotal KiB=$mem_kib UTC $(date -u +%FT%TZ)"
[[ $(docker_local version --format '{{.Server.Version}}') == 29.1.3 && $(uname -m) == x86_64 ]] ||
    die "worker seccomp baseline was reviewed for Docker Engine 29.1.3 on amd64"
echo 'Docker Engine 29.1.3'
docker_local compose version
require_free_space
(cd "$media" && sha256sum -c SHA256SUMS &&
    sha256sum -c "$repo/tests/integration/ducklake-artifacts/SHA256SUMS")

work=$(mktemp -d /var/tmp/wm41.XXXXXX)
state="$work/private"
export CATALOG_REPO_DIR=$PWD CATALOG_SCENARIO_DIR="$PWD/$suite"
export CATALOG_STAGE_DIR="$work/stage" CATALOG_COORD_DIR="$work/coord" CATALOG_ADMIN_FILE="$state/admin"
export S3_IDENTITIES_FILE="$state/bootstrap.json"
export WINDMILL_STATE_ADMIN_FILE="$state/state-admin" WINDMILL_SERVER_DB_URL_FILE="$state/server-url"
export WINDMILL_WORKER_SECCOMP_FILE="$work/worker-seccomp.json"
export WINDMILL_WORKER_DB_URL_FILE="$state/worker-url" WINDMILL_API_ADMIN_FILE="$state/api-admin"
unset LAKE_CATALOG_ID LAKE_OBJECTS_ID WINDMILL_STATE_ID
bridges=()
declare -a firewall_undo=()
clean() {
    local rc=$? bad=0 remaining rule
    trap - EXIT ERR
    set +e
    if [[ -n ${jobs_pid:-} ]]; then
        kill -TERM "$jobs_pid" 2>/dev/null
        wait "$jobs_pid"
    fi
    if declare -F dns_stop >/dev/null; then dns_stop || true; fi
    if declare -F traffic_cleanup >/dev/null; then traffic_cleanup || bad=1; fi
    if [[ -n ${LAKE_CATALOG_ID:-} && -n ${LAKE_OBJECTS_ID:-} && -n ${WINDMILL_STATE_ID:-} ]]; then
        compose down --volumes --timeout 25 || bad=1
    fi
    [[ -z $(docker_local ps -aq) && -z $(docker_local volume ls -q) ]] || bad=1
    if ((bad == 0)); then
        for net in "${bridges[@]}"; do docker_local network rm "$net" >/dev/null || bad=1; done
    fi
    remaining=$(docker_local network ls --no-trunc -q | sort) || bad=1
    [[ $remaining == "$network_baseline" ]] || bad=1
    if ((bad == 0)); then
        for ((i=${#firewall_undo[@]}-1; i>=0; i--)); do
            read -r -a rule <<<"${firewall_undo[i]}"
            "${rule[@]}" || bad=1
        done
    fi
    if ((bad == 0)) && mountpoint -q "$CATALOG_COORD_DIR"; then umount "$CATALOG_COORD_DIR" || bad=1; fi
    if ((bad == 0)); then
        rm -r -- "$work" || bad=1
        [[ ! -e $work ]] || bad=1
    fi
    if ((bad != 0)); then
        echo 'STOP: teardown unverified; retain isolation through guest poweroff'
        exit 1
    fi
    echo 'Phase 4 teardown verified: no project containers, volumes, bridges, firewall rules or private state'
    exit "$rc"
}
trap clean EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

verify_image source docker.io/library/postgres@sha256:cd0e9518bda5f2ea667ff84d22795d089720c883f288e215d97ce57437e8ef37 \
    d755a91aff87574a57060f86ecc0d55f83ccb51ceec6ec6f904c1210d018d998
verify_image seaweedfs docker.io/chrislusf/seaweedfs@sha256:7ca46aeae2f223b37e5d91593c17ab37738eec6df6ab69b48a0487f7643342b9 \
    340bc0cbb1eb0da6472bd45a7225dd9a48bae6d72771c98ead52200b5abd4352
verify_image client docker.io/library/python@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c \
    2986c55feb36e6cae00fa1fefb454283e4b33f35e75ff8bdd123b134130be301
timeout -k 3s 95s docker --host unix:///var/run/docker.sock load -i "$media/isolation.tar"
verify_image windmill-state docker.io/library/postgres@sha256:eece53c7c4410fb9c6556a19b8e0f2d61708a5893e2aa0a1e3c716661374ab18 \
    32f5fdbf4d27ebe0d4552313126a593400f40b21bff207e43617b2305838bce3
verify_image windmill ghcr.io/windmill-labs/windmill@sha256:f7eda36e78ba3df7ff566ff0a02b9af90d46311fca674b33d20de062efeacd89 \
    2034afd2004f01c81ba4cc7457c3524d7fef23469bb49077a6be432ea88b6ac3

python3 scripts/windmill/worker-seccomp.py "$media/docker-29.1.3-seccomp.json" "$WINDMILL_WORKER_SECCOMP_FILE"
bash "$suite/namespace.sh" \
    ghcr.io/windmill-labs/windmill@sha256:f7eda36e78ba3df7ff566ff0a02b9af90d46311fca674b33d20de062efeacd89 \
    "$WINDMILL_WORKER_SECCOMP_FILE"

mkdir "$CATALOG_COORD_DIR"
mount -t tmpfs -o size=1m,nr_inodes=64,uid=65534,gid=65534,mode=0700,nodev,nosuid,noexec tmpfs "$CATALOG_COORD_DIR"
mkdir -p "$CATALOG_STAGE_DIR/extensions" "$CATALOG_STAGE_DIR/wheel"
python3 -m zipfile -e "$media/duckdb_cli-linux-amd64.zip" "$CATALOG_STAGE_DIR"
python3 -m zipfile -e "$media"/duckdb-1.5.6-*.whl "$CATALOG_STAGE_DIR/wheel"
for ext in ducklake postgres_scanner httpfs; do
    gzip -dc "$media/$ext.duckdb_extension.gz" > "$CATALOG_STAGE_DIR/extensions/$ext.duckdb_extension"
done
chmod -R a+rX "$CATALOG_STAGE_DIR"
chmod a+x "$CATALOG_STAGE_DIR/duckdb"
python3 tests/integration/seaweedfs/credentials.py "$state"
chown 1000:1000 "$state/"{bootstrap,runtime}.json
for path in "$CATALOG_ADMIN_FILE" "$state/writer" "$state/reader" "$WINDMILL_STATE_ADMIN_FILE" \
    "$WINDMILL_API_ADMIN_FILE" "$state/server-password" "$state/worker-password"; do
    openssl rand -hex 24 > "$path"
done
chown 999:999 "$CATALOG_ADMIN_FILE" "$WINDMILL_STATE_ADMIN_FILE"
cat /proc/sys/kernel/random/uuid > "$state/catalog-id"
printf 'postgresql://wm41_server:wrong-password-control@windmill-db:5432/windmill\n' > "$WINDMILL_SERVER_DB_URL_FILE"
printf 'postgresql://wm41_worker:%s@windmill-db:5432/windmill\n' "$(<"$state/worker-password")" > "$WINDMILL_WORKER_DB_URL_FILE"
chown 1000:1000 "$WINDMILL_SERVER_DB_URL_FILE" "$WINDMILL_WORKER_DB_URL_FILE" "$WINDMILL_API_ADMIN_FILE"

modprobe br_netfilter
sysctl -w net.bridge.bridge-nf-call-iptables=1 net.bridge.bridge-nf-call-ip6tables=1
drop() {
    local table=$1 chain=$2
    shift 2
    ! "$table" -w 2 -C "$chain" "$@" -j DROP 2>/dev/null || die "firewall rule already exists"
    "$table" -w 2 -I "$chain" 1 "$@" -j DROP
    firewall_undo+=("$table -w 2 -D $chain $* -j DROP")
}
for suffix in c o w; do
    bridge="$project-$suffix"
    for table in iptables ip6tables; do
        drop "$table" INPUT -i "$bridge"
        drop "$table" DOCKER-USER -i "$bridge" ! -o "$bridge"
        if [[ $suffix == o ]]; then drop "$table" DOCKER-USER -i "$bridge" -o "$bridge" -p tcp --dport 18333; fi
    done
    id=$(docker_local network create --internal --ipv6 --opt "com.docker.network.bridge.name=$bridge" "$bridge")
    bridges+=("$id")
    [[ $(docker_local network inspect -f '{{.Id}} {{.Internal}} {{.EnableIPv6}}' "$id") == "$id true true" ]]
    timeout -k 3s 75s python3 -u scripts/isolation/preflight.py --network "$id"
done
export LAKE_CATALOG_ID=${bridges[0]} LAKE_OBJECTS_ID=${bridges[1]} WINDMILL_STATE_ID=${bridges[2]}
compose --profile catalog-client config --format json > "$work/model.json"
python3 "$suite/budget.py" --guest-cpus 6 --guest-mib "$((mem_kib / 1024))" < "$work/model.json"
# Preserve the exact model throughout startup. State URL contents change for
# the deliberate bad-password control, while their mount paths stay fixed.
check_config() {
    compose --profile catalog-client config --format json | cmp -s "$work/model.json" -
}
cid() { compose ps -q "$1"; }
inspect_service() {
    local service=$1 net=$2 member=$3 container
    container=$(cid "$service")
    [[ -n $container && -z $(docker_local port "$container") ]]
    [[ $(docker_local inspect -f '{{.HostConfig.Privileged}} {{len .NetworkSettings.Networks}} {{range .NetworkSettings.Networks}}{{.NetworkID}}{{end}} {{.ImageManifestDescriptor.Digest}}' "$container") == "false 1 $net sha256:$member" ]]
    docker_local inspect -f '{{json .HostConfig}}' "$container" | python3 -c '
import json, sys
host = json.load(sys.stdin)
assert host["NetworkMode"] != "host" and host["PidMode"] != "host" and host["IpcMode"] != "host"
assert "no-new-privileges:true" in [item.replace("=", ":", 1) for item in host["SecurityOpt"]]
assert not any("unconfined" in item for item in host["SecurityOpt"])
'
    echo "$service id=$container network=$net platform=$member ports=unpublished"
}
inspect_volume() {
    local service=$1 volume=$2 path=$3
    [[ $(docker_local inspect -f '{{range .Mounts}}{{if eq .Destination "'"$path"'"}}{{.Name}}{{end}}{{end}}' "$(cid "$service")") == "${project}_$volume" ]] ||
        die "$service has an unexpected data volume"
}
pg_catalog() {
    compose exec -T --user postgres lake-catalog \
        psql -Xwq -v ON_ERROR_STOP=1 -v VERBOSITY=terse -d lake_catalog "$@"
}
lake_client() {
    local role=$1 mode=$2
    shift 2
    python3 scripts/lake/session-input.py "$state" "$role" "$mode" none |
        compose run -T --rm --no-deps --pull never lake-client "$mode" "$@"
}
object_ready() {
    local status attempt
    for ((attempt=1; attempt<=25; attempt++)); do
        if status=$(compose exec -T object-store sh -ec '
            wget -q -T 1 -O /dev/null http://127.0.0.1:9333/readyz
            wget -q -T 1 -O - http://127.0.0.1:9333/dir/status
        ' 2>/dev/null) && python3 -c 'import json,sys; assert json.load(sys.stdin)["Topology"]["Max"]==4' <<<"$status" 2>/dev/null; then
            echo "SeaweedFS master and registered volume ready (poll $attempt)"
            return
        fi
        sleep 1
    done
    die "SeaweedFS topology readiness deadline"
}

check_config
compose up --no-build --pull never -d --wait --wait-timeout 30 lake-catalog object-store
inspect_service lake-catalog "$LAKE_CATALOG_ID" d755a91aff87574a57060f86ecc0d55f83ccb51ceec6ec6f904c1210d018d998
inspect_service object-store "$LAKE_OBJECTS_ID" 340bc0cbb1eb0da6472bd45a7225dd9a48bae6d72771c98ead52200b5abd4352
inspect_volume lake-catalog catalog-data /var/lib/postgresql/data
inspect_volume object-store object-data /data
object_ready
{
    printf '\\set writer_password %s\n\\set reader_password %s\n\\set catalog_id %s\n' \
        "$(<"$state/writer")" "$(<"$state/reader")" "$(<"$state/catalog-id")"
    cat config/lake/provision.sql
} | pg_catalog
lake_client writer s3-init
compose stop --timeout 25 object-store
compose rm -f object-store
export S3_IDENTITIES_FILE="$state/runtime.json"
compose --profile catalog-client config --format json > "$work/model.json"
compose up --no-build --pull never -d --wait --wait-timeout 30 object-store
inspect_service object-store "$LAKE_OBJECTS_ID" 340bc0cbb1eb0da6472bd45a7225dd9a48bae6d72771c98ead52200b5abd4352
inspect_volume object-store object-data /data
object_ready
sleep 15
lake_client reader s3-retired
rm -- "$state/bootstrap.json"
lake_client writer bootstrap
[[ $(pg_catalog -Atc 'UPDATE lake_control.dataset SET ready = true WHERE NOT ready RETURNING ready') == t ]]
lake_read() {
    lake_client reader python /scenario/lake-read.py
}
lake_read

compose up --no-build --pull never -d --wait --wait-timeout 90 windmill-db
inspect_service windmill-db "$WINDMILL_STATE_ID" 32f5fdbf4d27ebe0d4552313126a593400f40b21bff207e43617b2305838bce3
inspect_volume windmill-db windmill-data /var/lib/postgresql
state_sql() {
    compose exec -T --user postgres windmill-db \
        psql -Xwq -v ON_ERROR_STOP=1 -d windmill -At "$@"
}
state_query() { state_sql -c "$1"; }
state_login() {
    local identity=$1
    shift
    compose exec -T --user postgres windmill-db sh -ec '
        read -r PGPASSWORD
        export PGPASSWORD
        exec psql -Xwq -h 127.0.0.1 -v VERBOSITY=sqlstate -v ON_ERROR_STOP=1 -At "$@"
    ' state-login -U "wm41_$identity" "$@" < "$state/$identity-password"
}
{
    printf '\\set server_password %s\n\\set worker_password %s\n' \
        "$(<"$state/server-password")" "$(<"$state/worker-password")"
    cat config/windmill/state-roles.sql
} | state_sql
version=$(state_query 'SHOW server_version')
[[ $version == '18.7'* ]]
printf 'State PostgreSQL: %s\n' "$version"
check_config
if compose up --no-build --pull never -d --wait --wait-timeout 30 windmill-server >"$work/auth-control" 2>&1; then
    die "server became ready with a wrong state password"
fi
compose logs --no-color --tail 25 windmill-server > "$work/bad-server"
grep -qi 'password authentication failed' "$work/bad-server"
[[ $(docker_local inspect -f '{{.State.Health.Status}}' "$(compose ps -aq windmill-server)") != healthy ]]
echo 'Wrong state password: authentication rejected and server readiness blocked'
compose rm -fs windmill-server
printf 'postgresql://wm41_server:%s@windmill-db:5432/windmill\n' \
    "$(<"$state/server-password")" > "$WINDMILL_SERVER_DB_URL_FILE"
source "$suite/traffic.sh"
traffic_start
traffic_phase server-startup
if ! compose up --no-build --pull never -d --wait --wait-timeout 150 windmill-server; then
    compose logs --no-color --tail 20 windmill-server | python3 "$suite/redact.py" "$state"
    die "pinned server did not reach readiness with valid state credentials"
fi
inspect_service windmill-server "$WINDMILL_STATE_ID" 2034afd2004f01c81ba4cc7457c3524d7fef23469bb49077a6be432ea88b6ac3
[[ $(state_query 'SELECT count(*) > 0 AND bool_and(success) FROM _sqlx_migrations') == t ]]
echo 'State schema migration receipts successful'
source "$suite/state-grants.sh"
source "$suite/scenario.sh"
