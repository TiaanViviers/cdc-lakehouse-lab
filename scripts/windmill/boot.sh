#!/bin/bash
# NoCloud user-data for a disposable overlay. Output goes to the serial console.
set -Eeuo pipefail
umask 077
# Keep the runner stream separate from the base image's ttyS0 getty.
exec >/dev/ttyS1 2>&1
trap 'printf "Phase 4 bootstrap failed at line %s\n" "$LINENO" >&2' ERR
trap '
    status=$?
    trap - EXIT
    set +e
    if [[ -n ${engine_pid:-} ]]; then
        kill -TERM "$engine_pid" 2>/dev/null
        wait "$engine_pid"
    fi
    if mountpoint -q /mnt/exp034; then umount /mnt/exp034; fi
    printf "PHASE4_RESULT=%s\n" "$status"
    sync
    systemctl poweroff --no-block
' EXIT
echo 'Phase 4 NoCloud bootstrap'
[[ $(nproc) == 6 && $(ls /sys/class/net | sort | tr '\n' ' ') =~ ^(docker0\ )?lo\ $ ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
# The base may carry an enabled Engine. Stop it before using the fresh roots.
for unit in docker.socket docker.service containerd.service; do
    if [[ $(systemctl show -p LoadState --value "$unit") != not-found ]]; then
        systemctl stop "$unit"
    fi
done
! pgrep -x dockerd >/dev/null
swapoff -a
[[ $(findmnt -n -o SOURCE /) == /dev/vda1 ]]
[[ $(blockdev --getsize64 /dev/vda) == 21474836480 ]]
if (( $(blockdev --getsize64 /dev/vda1) < 20000000000 )); then
    growpart /dev/vda 1
    resize2fs /dev/vda1
fi
mkdir -p /mnt/exp034 /root/cdc41-repo /var/lib/cdc41 /run/cdc41
mount -o ro /dev/sr1 /mnt/exp034
(cd /mnt/exp034 && awk '$2=="repo.tar" {print}' SHA256SUMS | sha256sum -c -)
tar -xf /mnt/exp034/repo.tar -C /root/cdc41-repo
# The lake client reads this public, verified tree through a read-only
# bind mount as UID 65534. Private state is generated elsewhere.
chmod -R a+rX /root/cdc41-repo
cat > /run/cdc41/docker.json <<'JSON'
{"features":{"containerd-snapshotter":true},"iptables":true,"ip6tables":true,"default-ulimits":{"nofile":{"Name":"nofile","Soft":256,"Hard":256}}}
JSON
dockerd --config-file=/run/cdc41/docker.json \
    --data-root=/var/lib/cdc41/docker --exec-root=/run/cdc41/engine \
    --pidfile=/run/cdc41/docker.pid --host=unix:///var/run/docker.sock >/run/cdc41/engine.log 2>&1 &
engine_pid=$!
for ((i=0; i<30; i++)); do
    if docker --host unix:///var/run/docker.sock version --format '{{.Server.Version}}' 2>/dev/null; then break; fi
    if ! kill -0 "$engine_pid" 2>/dev/null; then tail -10 /run/cdc41/engine.log; exit 1; fi
    sleep 1
done
cd /root/cdc41-repo
timeout -k 60s 20m bash scripts/windmill/run.sh /mnt/exp034
