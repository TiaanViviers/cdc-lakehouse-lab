# Sourced by the isolated Phase 4 project owner.
server=$(cid windmill-server)
worker=
pid_of() { docker_local inspect -f '{{.State.Pid}}' "$1"; }
api() {
    timeout 6s nsenter --target "$(pid_of "$(cid windmill-server)")" --net \
        python3 "$suite/api.py" "$WINDMILL_API_ADMIN_FILE" "$@"
}
sample() {
    local names=(lake-catalog object-store windmill-db windmill-server)
    local service pid group cgroup mem quota pids fds
    local model="$work/model.json"
    if [[ -n $worker ]]; then names+=(windmill-worker); fi
    printf 'Resource sample UTC %s\n' "$(date -u +%FT%TZ)"
    require_free_space
    for service in "${names[@]}"; do
        pid=$(pid_of "$(cid "$service")")
        [[ $pid -gt 1 ]]
        group=$(awk -F: '$1=="0" {print $3}' "/proc/$pid/cgroup")
        cgroup="/sys/fs/cgroup$group"
        read -r mem quota pids fds < <(python3 -c '
from decimal import Decimal
import json, sys
s = json.load(open(sys.argv[1]), parse_float=Decimal)["services"][sys.argv[2]]
limit = s["ulimits"]["nofile"]
print(s["mem_limit"], int(Decimal(s["cpus"]) * 100000), s["pids_limit"], limit["hard"] if isinstance(limit, dict) else limit)
' "$model" "$service")
        [[ $(<"$cgroup/memory.max") == "$mem" && $(<"$cgroup/cpu.max") == "$quota 100000" &&
            $(<"$cgroup/memory.swap.max") == 0 && $(<"$cgroup/pids.max") == "$pids" &&
            $(awk '/^Max open files/ {print $4 ":" $5}' "/proc/$pid/limits") == "$fds:$fds" ]] ||
            die "$service effective execution limits differ from Compose"
        if ! awk '$1=="oom" || $1=="oom_kill" {if ($2 != 0) exit 1}' "$cgroup/memory.events"; then
            cat "$cgroup/memory.events"
            die "$service reported an OOM event"
        fi
        printf '%s effective memory=%s swap=0 cpu=%s/100000 pids=%s fds=%s; observed peak_bytes=%s peak_pids=%s cpu_use_usec=%s\n' \
            "$service" "$mem" "$quota" "$pids" "$fds" "$(<"$cgroup/memory.peak")" "$(<"$cgroup/pids.peak")" \
            "$(awk '$1=="usage_usec" {print $2}' "$cgroup/cpu.stat")"
    done
    for pair in catalog-data:196608 object-data:98304 windmill-data:524288; do
        local volume="${pair%:*}" size limit="${pair#*:}"
        size=$(du -sk "$(docker_local volume inspect -f '{{.Mountpoint}}' "${project}_$volume")")
        size=${size%%[[:space:]]*}
        ((size < limit)) || die "$volume exceeded allocated disk limit"
        echo "$volume allocated KiB=$size stop=$limit"
    done
    for pair in windmill-server:134217728 windmill-worker:268435456; do
        service=${pair%:*}
        [[ $service != windmill-worker || -n $worker ]] || continue
        local size
        size=$(docker_local inspect --size -f '{{.SizeRw}}' "$(cid "$service")")
        [[ $size =~ ^[0-9]+$ && $size -lt ${pair#*:} ]] || die "$service writable-layer limit crossed"
        echo "$service writable_bytes=$size stop=${pair#*:}"
    done
    state_query "SELECT usename, count(*) FROM pg_stat_activity WHERE datname='windmill' GROUP BY usename"
}

service_network() {
    local source=$1 target=$2 port=$3 source_pid
    shift 3
    source_pid=$(pid_of "$(cid "$source")")
    read -r ipv4 ipv6 < <(docker_local inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{.GlobalIPv6Address}}{{end}}' "$(cid "$target")")
    [[ -n $ipv4 && -n $ipv6 ]]
    [[ -z $(nsenter -t "$source_pid" -n ip -4 route show default) &&
        -z $(nsenter -t "$source_pid" -n ip -6 route show default) ]]
    timeout 6s nsenter -t "$source_pid" -n python3 "$suite/network.py" "$ipv4" "$ipv6" "$port" "$@"
    echo "Network namespace checks: $source -> $target both address families"
}
start_worker() {
    check_config
    compose up --no-build --pull never -d --no-deps windmill-worker
    worker=$(cid windmill-worker)
    local start_state prior_name=${2:-}
    for ((i=0; i<45; i++)); do
        start_state=$(docker_local inspect -f '{{.State.Status}}' "$worker")
        if [[ $start_state != running ]]; then
            compose logs --no-color --tail 40 windmill-worker | python3 "$suite/redact.py" "$state" >"$work/worker.log"
            grep -Em8 'ENABLE_UNSHARE_PID is set|Error: unshare|Flags:|NSJAIL.*failed' "$work/worker.log" || true
            docker_local inspect -f 'Worker exit={{.State.ExitCode}} OOMKilled={{.State.OOMKilled}} AppArmor={{.AppArmorProfile}}' "$worker"
            die "pinned worker exited before registration"
        fi
        if workers=$(api GET '/workers/list?ping_since=10') &&
            python3 -c '
import json, sys
workers = json.load(sys.stdin)
assert len(workers) == 1 and workers[0]["worker_group"] == "lab"
assert set(workers[0]["custom_tags"]) == {"lab-runtime", "dependency"}
assert "1.883.0" in workers[0]["wm_version"] and workers[0]["worker"] != sys.argv[1]
' "$prior_name" <<<"$workers" 2>/dev/null; then
            worker_name=$(jq -er '.[0].worker' <<<"$workers")
            python3 -c 'import json,sys; w=json.load(sys.stdin)[0]; print("Registered worker", w["worker"], w["wm_version"], w.get("job_isolation"))' <<<"$workers"
            break
        fi
        sleep 1
    done
    ((i < 45)) || die "worker did not register with exact group and tags"
    [[ $(docker_local inspect -f '{{.AppArmorProfile}} {{.HostConfig.CapDrop}}' "$worker") == 'docker-default [ALL]' ]]
    docker_local inspect -f '{{json .HostConfig.SecurityOpt}}' "$worker" |
        python3 -c '
import json, sys
opts = json.load(sys.stdin)
seccomp, = [item[8:] for item in opts if item.startswith(("seccomp=", "seccomp:"))]
with open(sys.argv[1]) as profile:
    assert json.loads(seccomp) == json.load(profile)
print("Worker uses the exact generated seccomp policy under docker-default AppArmor")
' "$WINDMILL_WORKER_SECCOMP_FILE"
    inspect_service windmill-worker "$WINDMILL_STATE_ID" 2034afd2004f01c81ba4cc7457c3524d7fef23469bb49077a6be432ea88b6ac3
    traffic_phase "$1"
    service_network windmill-worker windmill-db 5432
    service_network windmill-worker windmill-server 8000
}

api GET /version | grep -E '^CE .*1\.883\.0' || die "server version/edition mismatch"
api GET /health/detailed | python3 -c '
import json, sys
health = json.load(sys.stdin)
checks = health["checks"]
assert checks["database"]["healthy"] and checks["workers"]["active_count"] == 0
assert health["status"] == "degraded"
print("Authenticated API state:", health["status"], "database healthy; workers=0;",
      "process readiness flag=", checks["readiness"]["healthy"])
'
traffic_phase observer-controls
service_network windmill-server windmill-db 5432 --dns-control
service_network windmill-db windmill-server 8000
sample
docker_local info -f 'Guest Engine security options {{json .SecurityOptions}}'
sysctl -e user.max_user_namespaces kernel.apparmor_restrict_unprivileged_userns
api POST /settings/global/disable_hub '{"value":true}' >/dev/null
api POST /settings/global/sync_hub_resource_types_daily '{"value":false}' >/dev/null
api POST /settings/global/custom_tags '{"value":["chromium","lab-runtime(lab_runtime)"]}' >/dev/null
traffic_phase worker-startup
start_worker worker-controls
sample

dns_pids=()
dns_stop() {
    local observer bad=0
    for observer in "${dns_pids[@]}"; do kill -TERM "$observer" 2>/dev/null || bad=1; done
    for observer in "${dns_pids[@]}"; do wait "$observer" || bad=1; done
    dns_pids=()
    return "$bad"
}
echo controls > "$work/dns-phase"
for target in server worker; do
    target_pid=$(pid_of "$(cid "windmill-$target")")
    nsenter -t "$target_pid" -n python3 "$suite/dns.py" "$work" "$target" &
    dns_pids+=("$!")
    for ((i=0; i<25; i++)); do
        [[ ! -f $work/dns-$target.ready ]] || break
        kill -0 "${dns_pids[-1]}" || die "loopback observer exited before readiness"
        sleep .1
    done
    [[ -f $work/dns-$target.ready ]] || die "bounded loopback observer did not start"
    timeout 7s nsenter -t "$target_pid" -n python3 "$suite/network.py" --dns-control
    for ((i=0; i<25; i++)); do
        [[ ! -f $work/dns-$target.calibrated ]] || break
        sleep .1
    done
    [[ -f $work/dns-$target.calibrated ]] || die "loopback observer did not see both controls"
done

ns_api() {
    nsenter --target "$(pid_of "$(cid windmill-server)")" --net \
        python3 "$suite/flows.py" "$WINDMILL_API_ADMIN_FILE" "$@"
}
python3 - "$(pid_of "$worker")" >"$work/worker-context.json" <<'PYCONTEXT'
import json, os, pathlib, sys
proc = pathlib.Path("/proc") / sys.argv[1]
path = (proc / "cgroup").read_text().split("0::", 1)[1].strip()
context = {f"{kind}_namespace": os.readlink(proc / "ns" / kind) for kind in ("pid", "user", "net")}
context["cgroup_inode"] = pathlib.Path("/sys/fs/cgroup", path.lstrip("/")).stat().st_ino
print(json.dumps(context))
PYCONTEXT
ns_api submit "$work/job-records.json" "$work/worker-context.json" "$traffic_instance/trace_marker" \
    > >(python3 "$suite/redact.py" "$state") 2>&1 &
jobs_pid=$!
while kill -0 "$jobs_pid" 2>/dev/null; do
    sample
    sleep 1
done
if ! wait "$jobs_pid"; then
    jobs_pid=
    compose logs --no-color --tail 20 windmill-server windmill-worker | python3 "$suite/redact.py" "$state"
    die "Flow scenario failed"
fi
jobs_pid=
dns_stop || die "loopback DNS evidence incomplete or non-lab lookup observed"
route_receipts() {
    local job_ids
    job_ids=$(python3 - "$work/job-records.json" <<'PYIDS'
import json, sys
from uuid import UUID
with open(sys.argv[1]) as evidence:
    ids = [str(UUID(record["id"])) for record in json.load(evidence)]
assert len(set(ids)) == len(ids) == 5
print(",".join("'" + job_id + "'" for job_id in ids))
PYIDS
)
    state_query "SELECT id, worker FROM v2_job_completed WHERE id IN ($job_ids) ORDER BY id"
}
route_receipts > "$work/routes"
[[ $(wc -l < "$work/routes") == 5 && $(cut -d '|' -f2 "$work/routes" | sort -u) == "$worker_name" ]]
echo 'All five persisted job IDs routed to the single registered worker.'
cat "$work/routes"
traffic_phase retention
lake_read

retained=$(docker_local volume inspect -f '{{.Name}} {{.Mountpoint}}' "${project}_windmill-data")
old_server=$server old_worker=$worker old_worker_name=$worker_name
traffic_phase replacement
compose stop --timeout 25 windmill-worker windmill-server
compose rm -f windmill-server windmill-worker
check_config
compose up --no-build --pull never -d --wait --wait-timeout 150 windmill-server
server=$(cid windmill-server)
inspect_service windmill-server "$WINDMILL_STATE_ID" 2034afd2004f01c81ba4cc7457c3524d7fef23469bb49077a6be432ea88b6ac3
start_worker replacement-controls "$old_worker_name"
traffic_phase retention
[[ $server != "$old_server" && $worker != "$old_worker" ]]
[[ $(docker_local volume inspect -f '{{.Name}} {{.Mountpoint}}' "${project}_windmill-data") == "$retained" ]]
timeout -k 2s 20s nsenter --target "$(pid_of "$server")" --net \
    python3 "$suite/flows.py" "$WINDMILL_API_ADMIN_FILE" reconcile "$work/job-records.json" |
    python3 "$suite/redact.py" "$state"
route_receipts | cmp -s "$work/routes" -
echo 'Persisted routing receipts matched after replacement.'
sample
lake_read
traffic_finish
