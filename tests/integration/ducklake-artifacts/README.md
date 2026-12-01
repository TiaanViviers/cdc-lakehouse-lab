# Standalone DuckLake artifact smoke

This experiment owns staging and version verification for issue #66. The DuckDB wheel
initializes a fresh stock PostgreSQL catalog and writes two synthetic rows through
DuckLake to a local Parquet file. The CLI opens an independent, read-only attachment
with a different PostgreSQL login. See [EXP-025](../../../docs/experiments/EXP-025-standalone-ducklake-artifacts.md).

## Online staging

Run from the repository root. Choose an empty private staging directory outside the repository.

```bash
set -euo pipefail
umask 077
media=$(mktemp -d)
repo=$PWD
suite=tests/integration/ducklake-artifacts
get() { curl -fLsS --max-time 90 -o "$media/$1" "$2"; }
python3 "$suite/verify_oci.py"
get duckdb_cli-linux-amd64.zip https://github.com/duckdb/duckdb/releases/download/v1.5.6/duckdb_cli-linux-amd64.zip
wheel=duckdb-1.5.6-cp312-cp312-manylinux_2_26_x86_64.manylinux_2_28_x86_64.whl
get "$wheel" "https://files.pythonhosted.org/packages/4c/99/be75c788a492f8d77b7a1cdc1b19939ae7be0007f2028691ad371a1a33ee/$wheel"
for ext in ducklake postgres_scanner httpfs; do
    get "$ext.duckdb_extension.gz" "https://extensions.duckdb.org/v1.5.6/linux_amd64/$ext.duckdb_extension.gz"
done
get wrong-ducklake.duckdb_extension.gz https://extensions.duckdb.org/v1.5.1/linux_amd64/ducklake.duckdb_extension.gz
python3 scripts/source/stage-image.py "$media/source.tar"
cp /path/to/approved/probe.tar "$media/probe.tar"
(cd "$media" && sha256sum source.tar probe.tar > OCI-SHA256SUMS)
(cd "$media" && sha256sum -c "$repo/$suite/SHA256SUMS")
tar -cf "$media/probe.tar.bundle" "$suite" scripts/isolation
xorriso -as mkisofs -quiet -r -J -o ducklake-artifacts.iso "$media"
```

Obtain the probe archive using the [existing source-isolation recipe](../../../docs/source-runbook.md#reproduce-the-negative-experiment).
Tar wrapper bytes can vary with staging. The transfer manifest covers the exact
wrapper bytes from staging, and the guest verifies the immutable PostgreSQL OCI
index and member digests and the pinned probe image identity independently.

## Disconnected guest

Take the [existing VM lease](../../../docs/cdc-consumer.md),
using a fresh overlay of the approved lab guest and read-only ISO. Hold the
exclusive lock until QEMU exits. For example, with an approved qcow2 base
and writable directory for the overlay:

```bash
qemu-img create -f qcow2 -F qcow2 -b "$approved_base" ducklake-artifacts.qcow2
flock -x /tmp/cdc-lab-vm-runtime.lock qemu-system-x86_64 \
    -enable-kvm -cpu host -smp 2 -m 2048 -nic none -display none -serial stdio -monitor none \
    -drive if=virtio,file=ducklake-artifacts.qcow2,format=qcow2 \
    -drive file=ducklake-artifacts.iso,media=cdrom,readonly=on
```

Use the guest's local rootful Docker Engine with the containerd image store and
iptables in both address families. From its root console, once Docker is ready:

```bash
mkdir /mnt/probe /root/probe
mount -o ro /dev/sr0 /mnt/probe
tar -xf /mnt/probe/probe.tar.bundle -C /root/probe
timeout -k 25s 360s bash /root/probe/tests/integration/ducklake-artifacts/run.sh /mnt/probe
printf 'probe exit %d\n' "$?"
umount /mnt/probe
poweroff
```

Expect exit 0, denial of a file open on the PostgreSQL bootstrap secret by the
actual client UID/GID, exact engine and extension identities, exact payload,
wrong-build and signature rejection, PostgreSQL format 1.0, and the cleanup marker. Preserve
console evidence before disposing of the overlay. If cleanup reports uncertainty,
retain the guest evidence and protections and power off under the same lease.
