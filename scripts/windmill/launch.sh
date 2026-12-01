#!/usr/bin/env bash
# Launch the disconnected Phase 4 guest from an approved base and a verified ISO.
set -euo pipefail
umask 077
base=$(realpath "${1:?approved qcow2 base required}")
iso=$(realpath "${2:?read-only experiment ISO required}")
checksum=$(realpath "${3:?ISO SHA-256 file required}")
run=$(realpath -m "${4:?new private evidence directory required}")
here=$(dirname "$(realpath "$0")")
[[ -f $base && -f $iso && -f $checksum ]]
[[ $run != *','* && $iso != *','* ]]
exec 9>>/tmp/cdc-lab-vm-runtime.lock
flock -n -x 9 || { echo 'STOP: exclusive VM lease is occupied'; exit 1; }
mkdir -m 700 "$run"
{
    available=$(awk '/^MemAvailable:/ {print int($2/1024)}' /proc/meminfo)
    free=$(df -Pm "$run" | awk 'NR==2{print $4}')
    printf 'Host preflight: available RAM=%s MiB CPUs=%s disk free=%s MiB\n' "$available" "$(nproc)" "$free"
    # Reserve 1.5 GiB beyond the guest for QEMU and the host. Budget the
    # maximum overlay and additional working space for the launcher.
    ((available >= 6656 && $(nproc) >= 6 && free >= 22528))
    [[ -r /dev/kvm && -w /dev/kvm ]]
    ! pgrep -x qemu-system-x86 >/dev/null
    expected=$(awk 'NR==1 && length($1)==64 {print $1} END {if (NR != 1) exit 1}' "$checksum")
    [[ $expected =~ ^[a-f0-9]{64}$ ]]
    printf '%s  %s\n' "$expected" "$iso" | sha256sum -c
    qemu-img create -q -f qcow2 -F qcow2 -b "$base" "$run/guest.qcow2" 20G
    mkdir "$run/seed"
    cp "$here/boot.sh" "$run/seed/user-data"
    printf 'instance-id: cdc41-%s\nlocal-hostname: cdc41\n' "$(openssl rand -hex 8)" > "$run/seed/meta-data"
    printf 'version: 2\nethernets: {}\n' > "$run/seed/network-config"
    xorriso -as mkisofs -quiet -V cidata -r -J -o "$run/seed.iso" "$run/seed"
    echo 'Lease held: 6 vCPU / 5120 MiB / 20 GiB virtual disk; QEMU -nic none'
} | tee "$run/host.log"
set +e
timeout --foreground -k 15s 24m qemu-system-x86_64 \
    -enable-kvm -cpu host -smp 6 -m 5120 -nic none -display none -monitor none \
    -serial "file:$run/console.log" -serial "file:$run/runtime.log" \
    -drive "if=virtio,file=$run/guest.qcow2,format=qcow2" \
    -drive "file=$run/seed.iso,media=cdrom,readonly=on" \
    -drive "file=$iso,media=cdrom,readonly=on"
status=$?
set -e
echo "QEMU exit=$status after lease-held run" | tee -a "$run/host.log"
test "$status" -eq 0
grep -q 'reboot: Power down' "$run/console.log"
rm -- "$run/guest.qcow2"
test ! -e "$run/guest.qcow2"
echo 'Guest poweroff verified; releasing exclusive lease' | tee -a "$run/host.log"
grep -a '^PHASE4_RESULT=' "$run/runtime.log" | tr -d '\r' | grep -qx 'PHASE4_RESULT=0'
