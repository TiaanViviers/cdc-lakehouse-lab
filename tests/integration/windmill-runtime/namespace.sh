#!/usr/bin/env bash
# Namespace attribution in the already verified disconnected Phase 4 guest.
set -Eeuo pipefail
image=${1:?pinned worker image required}
trace_root=/sys/kernel/tracing
mounted=0
instance=
cleanup() {
    if [[ -n $instance ]]; then
        echo 0 > "$instance/tracing_on"
        rmdir "$instance"
    fi
    if ((mounted)); then umount "$trace_root"; fi
}
trap cleanup EXIT
if ! mountpoint -q "$trace_root"; then
    mount -t tracefs -o nodev,nosuid,noexec tracefs "$trace_root"
    mounted=1
fi
instance="$trace_root/instances/cdc41-namespace"
mkdir "$instance"
echo 16 > "$instance/buffer_size_kb"
echo 0 > "$instance/tracing_on"
for event in sys_enter_unshare sys_exit_unshare; do
    echo 1 > "$instance/events/syscalls/$event/enable"
done
docker info -f 'Namespace diagnostic Engine {{.ServerVersion}} security {{json .SecurityOptions}}'
sysctl -e user.max_user_namespaces user.max_pid_namespaces kernel.unprivileged_userns_clone \
    kernel.apparmor_restrict_unprivileged_userns
probe='
    printf "unshare version: "; unshare --version | head -1
    printf "AppArmor: "; cat /proc/self/attr/current
    grep -E "^(Uid|CapEff|CapBnd|NoNewPrivs|Seccomp|Seccomp_filters):" /proc/self/status
    printf "outer PID namespace: "; readlink /proc/self/ns/pid
    exec unshare "$@" sh -ec '\''
        printf "inner PID namespace: "; readlink /proc/self/ns/pid
        printf "inner PID=%s UID=%s\n" "$$" "$(id -u)"
        test "$$" -eq 1
    '\''
'
same_flags=(--user --map-root-user --pid --fork)
unprivileged=(setpriv --reuid=1000 --regid=1000 --clear-groups
    --bounding-set=-all --inh-caps=-all --ambient-caps=-all --no-new-privs)
run_case() {
    local label=$1 rc=0
    shift
    echo "Namespace control: $label"
    : > "$instance/trace"
    echo 1 > "$instance/tracing_on"
    timeout -k 1s 8s "$@" || rc=$?
    echo 0 > "$instance/tracing_on"
    echo "Namespace control exit=$rc"
    awk '/unshare-[0-9]+.*sys_(enter|exit)_unshare/ {print; found++}
         END {if (!found) print "No unshare syscall trace event"}' "$instance/trace"
    ((rc < 124))
}
run_case docker-default docker run --rm --network none --pull never --user 1000:1000 \
    --cap-drop ALL --security-opt no-new-privileges:true --pids-limit 24 --cpus .5 \
    --memory 96m --memory-swap 96m --ulimit nofile=128:128 --log-driver none \
    --entrypoint /bin/sh "$image" -ec "$probe" probe "${same_flags[@]}"
run_case guest-pid-with-capability sh -ec "$probe" probe --pid --fork
run_case guest-pid-without-capability "${unprivileged[@]}" sh -ec "$probe" probe --pid --fork
run_case guest-user-and-pid "${unprivileged[@]}" sh -ec "$probe" probe "${same_flags[@]}"
if command -v aa-exec >/dev/null; then
    run_case guest-docker-default-without-container-filter aa-exec -p docker-default -- \
        "${unprivileged[@]}" sh -ec "$probe" probe "${same_flags[@]}"
else
    echo 'AppArmor-only comparison unavailable: aa-exec absent'
fi
journalctl -k -b --no-pager -o cat -g 'apparmor="DENIED".*(userns|comm="unshare"|comm="setpriv")' -n 8 || true
