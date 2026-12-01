#!/usr/bin/env bash
# Run as root from the repo root inside a fresh disconnected VM.
set -Eeuo pipefail
trap 'printf "Harness failed at line %s\n" "$LINENO" >&2' ERR
umask 077
export LC_ALL=C COMPOSE_PROGRESS=plain
export COMPOSE_PROJECT_NAME="cdc-s3-$(openssl rand -hex 4)"
work="$PWD/secrets/$COMPOSE_PROJECT_NAME"
volume="${COMPOSE_PROJECT_NAME}_object-data"
peer="${COMPOSE_PROJECT_NAME}-peer"
br="$COMPOSE_PROJECT_NAME"
client_image=docker.io/library/python@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c
store_image=$(awk '/^    image:/ {print $2}' compose.storage.yaml)

die() { printf 'STOP: %s\n' "$*" >&2; exit 1; }
labdocker() { timeout -k 3s 35s docker --host unix:///var/run/docker.sock "$@"; }
compose() { labdocker compose -f compose.storage.yaml --profile storage "$@"; }

[[ $EUID == 0 && $(systemd-detect-virt --vm) =~ ^(kvm|qemu)$ ]] ||
    die "requires the disposable local KVM guest"
[[ $(nproc) == 2 && $(awk '/^MemTotal:/ {print $2}' /proc/meminfo) -le 2097152 ]] ||
    die "unexpected guest CPU or memory envelope"
[[ $(ls /sys/class/net | sort | tr '\n' ' ') == 'docker0 lo ' && -z $(ip route show default) &&
   -z $(ip -6 route show default) ]] || die "fresh disconnected guest with Docker required"
containers=$(labdocker ps -aq)
[[ -z $containers ]] || die "guest already has containers"
network_baseline=$(labdocker network ls --no-trunc -q | sort)
[[ $br =~ ^cdc-s3-[0-9a-f]{8}$ ]] || die "project identity invalid"
! labdocker volume inspect "$volume" >/dev/null 2>&1 || die "volume already exists"

date -u +%FT%TZ
uname -r
ip -br link
labdocker version --format 'Docker {{.Server.Version}}'
labdocker compose version
python3 --version
for image in "$store_image" "$client_image"; do
    labdocker image inspect --platform linux/amd64 "$image" --format '{{.Os}}/{{.Architecture}} {{.Id}} {{json .RepoDigests}}'
    test "$(labdocker image inspect -f '{{.Id}}' "$image")" = "${image##*@}" ||
        die "loaded image index differs from its pin"
done
docker_root=$(labdocker info --format '{{.DockerRootDir}}')
echo "Limits: guest 2 CPU/2048 MiB; store 0.75 CPU/512 MiB/96 PIDs/256 FDs;" \
     "peer 0.5 CPU/96 MiB/32 PIDs/64 FDs; no swap; one HTTP connection at a time;" \
     "12s HTTP/35s Docker deadline, zero S3 retries; 96 MiB disk stop threshold;" \
     "store logs 2 x 2 MiB; peer logs disabled."
disk_free() {
    local free
    free=$(df -Pk "$docker_root" | awk 'NR==2{print $4}')
    echo "Docker filesystem free KiB=$free"
    ((free > 1048576)) || die "disk headroom boundary crossed"
}
disk_free

mkdir -m 0700 -p secrets
unset LAKE_OBJECTS_ID
declare -a firewall_undo=()
cleanup() {
    local result=$?
    trap - EXIT
    set +e
    local clean=0
    if [[ -n ${LAKE_OBJECTS_ID:-} ]]; then
        # Keep the firewall in place if a workload or its bridge cannot be removed.
        if [[ $(labdocker ps -aq --filter "name=^/$peer$") ]]; then
            labdocker rm -fv "$peer" >/dev/null || clean=1
        fi
        compose down --volumes --timeout 25 || clean=1
        local remaining_containers remaining_volumes
        remaining_containers=$(labdocker ps -aq) || clean=1
        remaining_volumes=$(labdocker volume ls -q --filter "name=^$volume$") || clean=1
        [[ -z $remaining_containers && -z $remaining_volumes ]] || clean=1
        if ((clean == 0)); then
            labdocker network rm "$LAKE_OBJECTS_ID" >/dev/null || clean=1
        fi
        [[ $(labdocker network ls --no-trunc -q | sort) == "$network_baseline" ]] || clean=1
        if ((clean == 0)); then
            for ((i=${#firewall_undo[@]}-1; i>=0; i--)); do
                local -a rule
                read -r -a rule <<< "${firewall_undo[i]}"
                "${rule[@]}" || clean=1
            done
        fi
    fi
    if [[ -d $work ]]; then
        rm -f -- "$work/bootstrap.json" "$work/runtime.json" && rmdir -- "$work" || clean=1
    fi
    if ((clean == 0)); then
        echo "Teardown: project containers, disposable volume, bridge, firewall rules and credentials removed"
    else
        echo "STOP: teardown incomplete; discard this guest before releasing the runtime lease" >&2
        ((result != 0)) || result=1
    fi
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
python3 tests/integration/seaweedfs/credentials.py "$work"
chown 1000:1000 "$work/bootstrap.json" "$work/runtime.json"
export S3_IDENTITIES_FILE="$work/bootstrap.json"
LAKE_OBJECTS_ID=$(labdocker network create --internal --ipv6 \
    --opt "com.docker.network.bridge.name=$br" "$COMPOSE_PROJECT_NAME-lake")
export LAKE_OBJECTS_ID
labdocker network inspect "$LAKE_OBJECTS_ID" --format 'bridge={{.Id}} internal={{.Internal}} ipv6={{.EnableIPv6}}'
add_drop() {
    local fw=$1 chain=$2
    shift 2
    if "$fw" -C "$chain" "$@" -j DROP 2>/dev/null; then die "firewall rule already exists"; fi
    "$fw" -I "$chain" 1 "$@" -j DROP
    firewall_undo+=("$fw -D $chain $* -j DROP")
}
for fw in iptables ip6tables; do
    add_drop "$fw" INPUT -i "$br"
    add_drop "$fw" DOCKER-USER -i "$br" ! -o "$br"
    # The embedded gateway uses the same bind address for S3 HTTP and S3 gRPC.
    add_drop "$fw" DOCKER-USER -i "$br" -o "$br" -p tcp --dport 18333
done
# This discrete guest needs bridged peer packets to reach DOCKER-USER.
modprobe br_netfilter
for setting in bridge-nf-call-iptables bridge-nf-call-ip6tables; do
    sysctl -w "net.bridge.$setting=1"
done

start_store() {
    timeout -k 5s 90s python3 -u scripts/isolation/preflight.py --network "$LAKE_OBJECTS_ID"
    test "$(labdocker network inspect -f '{{.Id}}' "$LAKE_OBJECTS_ID")" = "$LAKE_OBJECTS_ID"
    if ! compose up -d --no-build --pull never --wait --wait-timeout 25; then
        compose logs --tail 25 object-store | python3 tests/integration/seaweedfs/credentials.py redact "$S3_IDENTITIES_FILE"
        die "object store failed to become healthy"
    fi
    cid=$(compose ps -q object-store)
    test -n "$cid"
    test "$(labdocker inspect -f '{{.State.Health.Status}}' "$cid")" = healthy
    test -z "$(labdocker port "$cid")"
    test "$(labdocker inspect -f '{{range .NetworkSettings.Networks}}{{.NetworkID}}{{end}}' "$cid")" = "$LAKE_OBJECTS_ID"
    test "$(labdocker inspect -f '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}' "$cid")" = "$volume"
    labdocker inspect -f 'store={{.Id}} image={{.Image}} health={{.State.Health.Status}} portBindings={{json .HostConfig.PortBindings}} log={{json .HostConfig.LogConfig}}' "$cid"
    local manifest
    manifest=$(labdocker inspect --format '{{.ImageManifestDescriptor.Digest}}' "$cid")
    echo "Running store platform manifest $manifest"
    test "$manifest" = 'sha256:340bc0cbb1eb0da6472bd45a7225dd9a48bae6d72771c98ead52200b5abd4352' ||
        die "running SeaweedFS platform manifest differs from its pin"
    labdocker exec "$cid" weed version
}

sample() {
    disk_free
    local size
    labdocker exec "$cid" test -d /data/filer
    size=$(labdocker exec "$cid" du -sk /data)
    echo "Object volume allocated KiB: $size"
    (("${size%%[[:space:]]*}" < 98304)) || die "object volume stop threshold crossed"
    test "$(labdocker inspect -f '{{.State.Running}} {{.State.OOMKilled}}' "$cid")" = 'true false'
    test "$(labdocker exec "$cid" cat /sys/fs/cgroup/memory.max /sys/fs/cgroup/memory.swap.max \
        /sys/fs/cgroup/cpu.max /sys/fs/cgroup/pids.max)" = "$(printf '536870912\n0\n75000 100000\n96')"
    labdocker exec "$cid" sh -ec '
        cd /sys/fs/cgroup
        for name in memory.max memory.swap.max memory.peak memory.events cpu.max cpu.stat pids.max pids.peak; do
            printf "%s " "$name"; cat "$name"
        done
        awk "\$1 == \"oom\" || \$1 == \"oom_kill\" {if (\$2 != 0) exit 1}" memory.events
        grep "Max open files" /proc/1/limits
        # 18333 in hexadecimal. Capture the real listener behind the peer DROP.
        cat /proc/net/tcp /proc/net/tcp6 | grep ":479D .* 0A "
    '
}
probe() {
    local stage=$1 config=$2
    echo "API stage: $stage"
    labdocker run --rm --name "$peer" -i --pull never --network "$LAKE_OBJECTS_ID" \
        --memory 96m --memory-swap 96m --cpus 0.5 --pids-limit 32 --ulimit nofile=64:64 \
        --read-only --cap-drop ALL --security-opt no-new-privileges --log-driver none \
        --mount "type=bind,src=$PWD/tests/integration/seaweedfs,dst=/probe,readonly" \
        "$client_image" python3 -B /probe/probe.py "$stage" <"$config"
}

compose config -q
start_store
sample
probe bootstrap "$work/bootstrap.json"
sample
probe exercise "$work/runtime.json"
probe control "$work/bootstrap.json"
sample
compose stop --timeout 25
test "$(labdocker inspect -f '{{.State.ExitCode}} {{.State.OOMKilled}}' "$cid")" = '0 false'
first=$cid
compose rm -f object-store
test "$(labdocker volume inspect -f '{{.Name}}' "$volume")" = "$volume"
export S3_IDENTITIES_FILE="$work/runtime.json"
start_store
test "$first" != "$cid"
echo "New container uses the same named volume $volume"
probe persisted "$work/bootstrap.json"
sample
for fw in iptables ip6tables; do
    "$fw" -vnL DOCKER-USER | awk -v br="$br" 'index($0,br)'
done
compose stop --timeout 25
test "$(labdocker inspect -f '{{.State.ExitCode}} {{.State.OOMKilled}}' "$cid")" = '0 false'
echo "PASS: API, authorization, replacement and resource checks"
