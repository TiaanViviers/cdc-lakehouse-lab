# Host tracing inside the disconnected guest. This only observes socket metadata.
traffic_root=/sys/kernel/tracing
traffic_instance=
traffic_mounted=0
traffic_probes=()
traffic_phase() { printf 'EXP034:%s\n' "$1" > "$traffic_instance/trace_marker"; }
traffic_cleanup() {
    local bad=0 probe
    if [[ -n ${trace_pid:-} ]]; then
        echo 0 > "$traffic_instance/tracing_on" || bad=1
        kill -TERM "$trace_pid" 2>/dev/null
        wait "$trace_pid" || true
        trace_pid=
    fi
    if [[ -n $traffic_instance ]]; then
        echo 0 > "$traffic_instance/tracing_on" || bad=1
        rmdir "$traffic_instance" || bad=1
    fi
    for probe in "${traffic_probes[@]}"; do
        printf -- '-:cdc41net/%s\n' "$probe" >> "$traffic_root/kprobe_events" || bad=1
    done
    if ((traffic_mounted)); then umount "$traffic_root" || bad=1; fi
    return "$bad"
}
traffic_start() {
    local probe pointer symbol length fetch bridge subnet
    if ! mountpoint -q "$traffic_root"; then
        mount -t tracefs -o nodev,nosuid,noexec tracefs "$traffic_root"
        traffic_mounted=1
    fi
    mkdir "$traffic_root/instances/cdc41-traffic"
    traffic_instance="$traffic_root/instances/cdc41-traffic"
    echo 0 > "$traffic_instance/tracing_on"
    echo 128 > "$traffic_instance/buffer_size_kb"
    echo 0 > "$traffic_instance/buffer_percent"
    echo mono > "$traffic_instance/trace_clock"
    for probe in connect sendto sendmsg; do
        case $probe in
            connect) symbol=__sys_connect pointer='$arg2' length='$arg3' fetch='+u' ;;
            sendto) symbol=__sys_sendto pointer='$arg5' length='$arg6' fetch='+u' ;;
            sendmsg)
                symbol=security_socket_sendmsg
                # On amd64, struct msghdr starts with msg_name and msg_namelen.
                pointer='+0($arg2)' length='+8($arg2)' fetch='+'
                ;;
        esac
        printf 'p:cdc41net/%s %s len=%s:s32 family=%s0(%s):u16 port=%s2(%s):x16 v4=%s4(%s):x32 a=%s8(%s):x32 b=%s12(%s):x32 c=%s16(%s):x32 d=%s20(%s):x32\n' \
            "$probe" "$symbol" "$length" "$fetch" "$pointer" "$fetch" "$pointer" \
            "$fetch" "$pointer" "$fetch" "$pointer" "$fetch" "$pointer" \
            "$fetch" "$pointer" "$fetch" "$pointer" >> "$traffic_root/kprobe_events"
        traffic_probes+=("$probe")
        echo '(family == 2 && len >= 16) || (family == 10 && len >= 28)' > "$traffic_instance/events/cdc41net/$probe/filter"
        echo 1 > "$traffic_instance/events/cdc41net/$probe/enable"
    done
    for suffix in c o w; do
        bridge="$project-$suffix"
        subnet=$(docker_local network inspect -f '{{range .IPAM.Config}}{{.Subnet}} {{end}}' "$bridge")
        printf '%s %s\n' "$bridge" "$subnet"
    done > "$work/trace-networks"
    echo 1 > "$traffic_instance/tracing_on"
    python3 "$suite/traffic.py" "$work/capture-ready" "$traffic_instance" < "$work/trace-networks" &
    trace_pid=$!
    for ((i=0; i<25; i++)); do
        [[ ! -f $work/capture-ready ]] || break
        kill -0 "$trace_pid" || die "traffic observer exited before readiness"
        sleep .1
    done
    [[ -f $work/capture-ready ]] || die "bounded traffic observer did not start"
}
traffic_finish() {
    echo 0 > "$traffic_instance/tracing_on"
    kill -TERM "$trace_pid"
    local status=0
    wait "$trace_pid" || status=$?
    trace_pid=
    [[ $status == 0 ]] || die "traffic observer incomplete or saw unexpected egress"
}
