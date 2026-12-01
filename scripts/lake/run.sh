#!/usr/bin/env bash
# Own one disposable standalone lake for the duration of a trusted scenario.
set -Eeuo pipefail
trap 'printf "Catalog runner failed at line %s\n" "$LINENO" >&2' ERR
umask 077
export LC_ALL=C COMPOSE_PROGRESS=plain

media=$(realpath "${1:?read-only media mount required}")
scenario=$(realpath "${2:?scenario shell file required}")
repo=$(dirname "$(realpath "$0")")/../..
cd "$repo"
export CATALOG_REPO_DIR=$PWD CATALOG_SCENARIO_DIR
CATALOG_SCENARIO_DIR=$(dirname "$scenario")
project=dl34-$(openssl rand -hex 3)
pg_bridge="$project-c"
s3_bridge="$project-o"

die() { printf 'STOP: %s\n' "$*" >&2; exit 1; }
docker_local() { timeout -k 3s 50s docker --host unix:///var/run/docker.sock "$@"; }
compose() {
    docker_local compose --env-file /dev/null -p "$project" \
        -f compose.storage.yaml -f compose.catalog.yaml --profile storage --profile catalog "$@"
}
pg_admin() {
    compose exec -T --user postgres lake-catalog \
        psql -X -w -q -v ON_ERROR_STOP=1 -v VERBOSITY=terse -U postgres -d lake_catalog "$@"
}

[[ $EUID == 0 && $(systemd-detect-virt --vm) =~ ^(kvm|qemu)$ ]] ||
    die "requires the disposable local KVM guest"
[[ $(nproc) == 2 && $(awk '/^MemTotal:/ {print $2}' /proc/meminfo) -le 2097152 ]] ||
    die "unexpected guest CPU or memory envelope"
[[ $(ls /sys/class/net | sort | tr '\n' ' ') == 'docker0 lo ' && -z $(ip -4 route show default) &&
    -z $(ip -6 route show default) ]] || die "fresh disconnected guest with Docker required"
[[ $(findmnt -n -o OPTIONS --mountpoint "$media") =~ (^|,)ro(,|$) ]] ||
    die "requires a read-only media mount"
[[ -f $scenario ]] || die "scenario missing"
existing_containers=$(docker_local ps -aq)
existing_volumes=$(docker_local volume ls -q)
[[ -z $existing_containers && -z $existing_volumes ]] || die "guest is not fresh"
network_baseline=$(docker_local network ls --no-trunc -q | sort)

echo "Project $project UTC $(date -u +%FT%TZ)"
docker_local version --format 'Docker Engine {{.Server.Version}}'
docker_local compose version
uname -r
echo 'Bounds: guest 2 CPU/2048 MiB; catalog .5 CPU/384 MiB/64 PIDs/256 FDs; object store .75 CPU/512 MiB/96 PIDs/256 FDs; two clients at .37 CPU/384 MiB/64 PIDs/128 FDs each, no swap.'
echo 'Bounds: eight PG connections (five unreserved), four per login, two scanner connections per process; one DuckDB thread/128 MB/no spill, one S3 upload thread.'
echo 'Bounds: SeaweedFS master/volume readiness 25 polls, 1s per loopback HTTP operation, 15s post-election warmup on preserved-volume starts.'
echo 'Bounds: PG connect/statement/lock 3/5/3s; DuckDB HTTP 5s/no retries; S3 setup HTTP 12s/no retries; client 40s, Docker 50s, isolation 75s/bridge; disk stops 192 MiB PGDATA, 96 MiB /data, 1 GiB free; PG logs 2x1 MiB, S3 logs 2x2 MiB, no client logs.'

docker_root=$(docker_local info --format '{{.DockerRootDir}}')
disk_free() {
    local free
    free=$(df -Pk "$docker_root" | awk 'NR==2{print $4}')
    ((free > 1048576)) || die "disk headroom boundary crossed"
    echo "Docker filesystem free KiB=$free"
}
disk_free
(cd "$media" && sha256sum -c SHA256SUMS &&
    sha256sum -c "$CATALOG_REPO_DIR/tests/integration/ducklake-artifacts/SHA256SUMS")

work=$(mktemp -d /var/tmp/catalog.XXXXXX)
state="$work/private"
# Runtime commands resolve by full Engine IDs. Clear inherited values before provisioning.
unset LAKE_CATALOG_ID LAKE_OBJECTS_ID
declare -a firewall_undo=()
cleanup() {
    local rc=$? clean=0 remaining
    trap - EXIT ERR
    set +e
    if [[ -n ${LAKE_CATALOG_ID:-} && -n ${LAKE_OBJECTS_ID:-} ]]; then
        if ((rc != 0)) && [[ -f ${S3_IDENTITIES_FILE:-} ]]; then
            compose logs --no-color --tail 50 object-store 2>&1 |
                python3 tests/integration/seaweedfs/credentials.py redact "$S3_IDENTITIES_FILE"
        fi
        compose down --volumes --timeout 25 || clean=1
    fi
    remaining=$(docker_local ps -aq) || clean=1
    [[ -z $remaining ]] || clean=1
    remaining=$(docker_local volume ls -q) || clean=1
    [[ -z $remaining ]] || clean=1
    if ((clean == 0)); then
        for network in "${LAKE_CATALOG_ID:-}" "${LAKE_OBJECTS_ID:-}"; do
            [[ -z $network ]] || docker_local network rm "$network" >/dev/null || clean=1
        done
    fi
    remaining=$(docker_local network ls --no-trunc -q | sort) || clean=1
    [[ $remaining == "$network_baseline" ]] || clean=1
    if ((clean == 0)) && mountpoint -q "$work/coord"; then
        umount "$work/coord" || clean=1
    fi
    if ((clean == 0)); then
        for ((i=${#firewall_undo[@]}-1; i>=0; i--)); do
            local -a rule
            read -r -a rule <<< "${firewall_undo[i]}"
            "${rule[@]}" || clean=1
        done
        rm -rf -- "$work" || clean=1
    fi
    if ((clean == 0)); then
        echo 'Teardown verified: no containers or named volumes; bridges, firewall rules and private state removed'
    else
        echo 'STOP: cleanup unverified; retain isolation and power off guest under lease' >&2
        rc=1
    fi
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

verify_image() {
    local archive=$1 image=$2 member=$3 index=${2##*@sha256:} digest
    for digest in "$index" "$member"; do
        timeout -k 2s 20s tar -xOf "$media/$archive.tar" "blobs/sha256/$digest" |
            sha256sum -c <(printf '%s  -\n' "$digest")
    done
    timeout -k 3s 95s docker --host unix:///var/run/docker.sock load -i "$media/$archive.tar"
    [[ $(docker_local image inspect --platform linux/amd64 -f '{{.Os}}/{{.Architecture}} {{.Id}}' "$image") == "linux/amd64 sha256:$member" ]]
}
verify_image source docker.io/library/postgres@sha256:cd0e9518bda5f2ea667ff84d22795d089720c883f288e215d97ce57437e8ef37 \
    d755a91aff87574a57060f86ecc0d55f83ccb51ceec6ec6f904c1210d018d998
verify_image seaweedfs docker.io/chrislusf/seaweedfs@sha256:7ca46aeae2f223b37e5d91593c17ab37738eec6df6ab69b48a0487f7643342b9 \
    340bc0cbb1eb0da6472bd45a7225dd9a48bae6d72771c98ead52200b5abd4352
verify_image client docker.io/library/python@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c \
    2986c55feb36e6cae00fa1fefb454283e4b33f35e75ff8bdd123b134130be301
timeout -k 3s 95s docker --host unix:///var/run/docker.sock load -i "$media/isolation.tar"
disk_free

export CATALOG_STAGE_DIR="$work/stage" CATALOG_ADMIN_FILE="$state/admin" CATALOG_COORD_DIR="$work/coord"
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
openssl rand -hex 24 > "$CATALOG_ADMIN_FILE"
chown 999:999 "$CATALOG_ADMIN_FILE"
for role in writer reader; do openssl rand -hex 24 > "$state/$role"; done
cat /proc/sys/kernel/random/uuid > "$state/catalog-id"
export S3_IDENTITIES_FILE="$state/bootstrap.json"

modprobe br_netfilter
for setting in bridge-nf-call-iptables bridge-nf-call-ip6tables; do
    sysctl -w "net.bridge.$setting=1"
done
add_drop() {
    local fw=$1 chain=$2
    shift 2
    if "$fw" -w 2 -C "$chain" "$@" -j DROP 2>/dev/null; then die "firewall rule exists"; fi
    "$fw" -w 2 -I "$chain" 1 "$@" -j DROP
    firewall_undo+=("$fw -w 2 -D $chain $* -j DROP")
}
for br in "$pg_bridge" "$s3_bridge"; do
    for fw in iptables ip6tables; do
        add_drop "$fw" INPUT -i "$br"
        add_drop "$fw" DOCKER-USER -i "$br" ! -o "$br"
    done
done
for fw in iptables ip6tables; do
    add_drop "$fw" DOCKER-USER -i "$s3_bridge" -o "$s3_bridge" -p tcp --dport 18333
done
LAKE_CATALOG_ID=$(docker_local network create --internal --ipv6 \
    --opt "com.docker.network.bridge.name=$pg_bridge" "$project-catalog")
LAKE_OBJECTS_ID=$(docker_local network create --internal --ipv6 \
    --opt "com.docker.network.bridge.name=$s3_bridge" "$project-objects")
export LAKE_CATALOG_ID LAKE_OBJECTS_ID

verify_isolation() {
    for net in "$LAKE_CATALOG_ID" "$LAKE_OBJECTS_ID"; do
        [[ $(docker_local network inspect -f '{{.Id}} {{.Internal}} {{.EnableIPv6}}' "$net") == "$net true true" ]]
        timeout -k 3s 75s python3 -u scripts/isolation/preflight.py --network "$net"
    done
}
check_service() {
    local service=$1 net=$2 volume=$3 mount_path=$4 member=$5 cid ports
    cid=$(compose ps -q "$service")
    [[ -n $cid ]]
    ports=$(docker_local port "$cid")
    [[ -z $ports ]]
    [[ $(docker_local inspect -f '{{len .NetworkSettings.Networks}} {{range .NetworkSettings.Networks}}{{.NetworkID}}{{end}}' "$cid") == "1 $net" ]]
    [[ $(docker_local inspect -f '{{range .Mounts}}{{if eq .Destination "'"$mount_path"'"}}{{.Name}}{{end}}{{end}}' "$cid") == "${project}_$volume" ]]
    [[ $(docker_local inspect -f '{{.ImageManifestDescriptor.Digest}} {{.State.Health.Status}}' "$cid") == "sha256:$member healthy" ]]
    echo "$service container=$cid volume=${project}_$volume platform=sha256:$member ports=unpublished"
}
wait_for_object_topology() {
    local attempt status
    for ((attempt=1; attempt<=25; attempt++)); do
        if status=$(compose exec -T object-store sh -ec '
            wget -q -T 1 -O /dev/null http://127.0.0.1:9333/readyz
            wget -q -T 1 -O - http://127.0.0.1:9333/dir/status
        ' 2>/dev/null) &&
            python3 -c 'import json, sys; assert json.load(sys.stdin)["Topology"]["Max"] == 4' <<<"$status" 2>/dev/null; then
            echo "SeaweedFS master ready and volume server registered (poll $attempt)"
            return
        fi
        sleep 1
    done
    die "SeaweedFS master/volume readiness deadline"
}

start_services() {
    local storage_state=$1
    shift
    compose up -d --no-build --pull never --wait --wait-timeout 30 "$@"
    check_service lake-catalog "$LAKE_CATALOG_ID" catalog-data /var/lib/postgresql/data \
        d755a91aff87574a57060f86ecc0d55f83ccb51ceec6ec6f904c1210d018d998
    check_service object-store "$LAKE_OBJECTS_ID" object-data /data \
        340bc0cbb1eb0da6472bd45a7225dd9a48bae6d72771c98ead52200b5abd4352
    wait_for_object_topology
    if [[ $storage_state == preserved ]]; then
        # 4.55 rejects volume assignments for three 5s pulses after a
        # known-volume leader change, even after the node registers.
        sleep 15
        echo 'SeaweedFS preserved-volume leader warmup elapsed (15s)'
    fi
}

catalog_sample() {
    local pg_size s3_size service
    disk_free
    pg_size=$(compose exec -T lake-catalog du -sk /var/lib/postgresql/data)
    s3_size=$(compose exec -T object-store du -sk /data)
    pg_size=${pg_size%%[[:space:]]*}
    s3_size=${s3_size%%[[:space:]]*}
    echo "Named volume allocated KiB: catalog=$pg_size objects=$s3_size"
    ((pg_size < 196608 && s3_size < 98304)) || die "volume allocation stop threshold crossed"
    for service in lake-catalog object-store; do
        compose exec -T "$service" sh -ec '
            cd /sys/fs/cgroup
            test "$(cat memory.max memory.swap.max cpu.max pids.max)" = "$1"
            for name in memory.peak cpu.stat pids.peak; do printf "%s " "$name"; cat "$name"; done
            awk "\$1 == \"oom\" || \$1 == \"oom_kill\" {if (\$2 != 0) exit 1}" memory.events
        ' sh "$(if [[ $service == lake-catalog ]]; then printf '402653184\n0\n50000 100000\n64'; else printf '536870912\n0\n75000 100000\n96'; fi)"
    done
}

client() (
    local role=$1 mode=$2 control=$3 lock slot=
    shift 3
    [[ $role == reader || $role == writer ]] || die "unknown catalog role"
    # Each process owns a slot until its Compose run exits. At most two
    # bounded clients can run concurrently, including setup and controls.
    for lock in 1 2; do
        exec 8>"$work/slot-$lock"
        if flock -n 8; then slot=$lock; break; fi
    done
    [[ -n $slot ]] || die "two catalog clients are already active"
    local name="$project-client-$slot" rc=0
    python3 scripts/lake/session-input.py "$state" "$role" "$mode" "$control" |
        compose run -T --rm --no-deps --pull never --name "$name" lake-client "$mode" "$@" || rc=$?
    # Keep a slot closed if Compose was interrupted and the process cannot be removed.
    local lingering
    lingering=$(docker_local ps -aq --filter "name=^/$name$") &&
        { [[ -z $lingering ]] || docker_local rm -f "$lingering" >/dev/null; } || {
        touch "$work/client-cleanup-failed"
        exit 1
    }
    exit "$rc"
)

catalog_python() {
    [[ ! -e $work/client-cleanup-failed ]] || die "prior client cleanup failed"
    local role=$1 path=$2
    shift 2
    [[ $path =~ ^[A-Za-z0-9_-]+\.py$ && -f $CATALOG_SCENARIO_DIR/$path ]] ||
        die "script must be a Python file in the scenario directory"
    client "$role" python none "/scenario/$path" "$@"
}

catalog_cli() {
    [[ ! -e $work/client-cleanup-failed ]] || die "prior client cleanup failed"
    client "$1" cli none
}

catalog_bootstrap() {
    local ready
    ready=$(pg_admin -Atc 'SELECT ready FROM lake_control.dataset')
    case "$ready" in
        f)
            client writer bootstrap none
            [[ $(pg_admin -Atc 'UPDATE lake_control.dataset SET ready = true WHERE NOT ready RETURNING ready') == t ]]
            ;;
        t) ;;
        *) die "unexpected catalog bootstrap state" ;;
    esac
    printf 'SELECT 1;\n' | catalog_cli reader
}

catalog_replace() (
    # Replacing a service changes both endpoints for all clients.
    exec 8>"$work/slot-1" 9>"$work/slot-2"
    flock -n 8 && flock -n 9 || die "quiesce catalog clients before replacement"
    local first_pg first_s3 cid replacement_pg replacement_s3
    first_pg=$(compose ps -q lake-catalog)
    first_s3=$(compose ps -q object-store)
    catalog_sample
    compose stop --timeout 25 lake-catalog object-store
    for cid in "$first_pg" "$first_s3"; do
        [[ $(docker_local inspect -f '{{.State.ExitCode}} {{.State.OOMKilled}}' "$cid") == '0 false' ]]
    done
    compose rm -f lake-catalog object-store
    verify_isolation
    start_services preserved lake-catalog object-store
    replacement_pg=$(compose ps -q lake-catalog)
    replacement_s3=$(compose ps -q object-store)
    [[ $first_pg != "$replacement_pg" && $first_s3 != "$replacement_s3" ]]
    flock -u 8
    flock -u 9
    catalog_bootstrap
)

compose config -q
verify_isolation
start_services fresh lake-catalog object-store
catalog_sample
{
    printf '\\set writer_password %s\n\\set reader_password %s\n\\set catalog_id %s\n' \
        "$(<"$state/writer")" "$(<"$state/reader")" "$(<"$state/catalog-id")"
    cat config/lake/provision.sql
} | pg_admin
client writer s3-init none
# Remove the bootstrap identities before admitting any DuckLake client.
compose stop --timeout 25 object-store
compose rm -f object-store
export S3_IDENTITIES_FILE="$state/runtime.json"
start_services preserved object-store
client reader s3-retired none
rm -- "$state/bootstrap.json"
catalog_bootstrap
source "$scenario"
catalog_sample
