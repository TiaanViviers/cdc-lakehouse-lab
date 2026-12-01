# Phase 3 SeaweedFS storage contract

The [storage profile](../compose.storage.yaml) provides the S3 service for ticket [3.2 / #67](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/67). The PostgreSQL catalog, DuckLake and Parquet clients have separate integration tickets. [Phase 3 strategy](phase-3-storage-strategy.md)

| Interface | Contract |
| --- | --- |
| S3 endpoint | `http://object-store:8333` over the isolated `lake-objects` bridge. Use path-style addressing and SigV4 with region `us-east-1`. |
| Lake | `s3://lab-ducklake/`. The API probe uses synthetic `api/` keys in its own disposable volume. |
| Sibling | `s3://lab-s3-denial/`. Bootstrap seeds a known object here to distinguish authorization rejection from requests for missing data. |
| Reader | `Read:lab-ducklake` and `List:lab-ducklake`. |
| Writer | Reader grants plus `Write:lab-ducklake`, including overwrite, delete and multipart operations. |
| Bootstrap | `Admin:lab-ducklake` and `Admin:lab-s3-denial`. The replacement service receives a runtime identity file containing only reader and writer. |
| Persistence | The project-scoped `object-data` volume mounted at `/data` holds master state, volume files and the filer's LevelDB2 metadata. Preserve that volume and the runtime identity file together across container replacement. |
| Health | Loopback HTTP `/healthz`. The separate signed API checks measure readiness for object operations. |
| Peer boundary | Only the S3 HTTP listener is usable by application peers. Master, volume and filer bind to loopback, filer HTTP is disabled, and IPv4/IPv6 bridge rules drop TCP 18333 because SeaweedFS couples the S3 HTTP and internal gRPC bind addresses. The trial verifies host, cross-bridge and DNS denial as well. Docker publishes no ports. |

Identity JSON is private. Generate it per disposable project and mount a single file as a read-only Compose secret. The file must be accessible to SeaweedFS UID/GID 1000. The probe creates files with mode `0600` in a root-only directory, passes credentials to the bounded client on stdin and removes both files at teardown. Scope grants per bucket before supplying a client its own identity. This isolated HTTP endpoint uses temporary lab credentials. TLS, multi-user production policy and AWS compatibility require separate validation.

## Reproduce the disposable trial

On an online staging machine, prepare the pinned Linux amd64 images. The stager verifies the published index, reviewed platform member and all selected blobs. Obtain the existing v0.96.6 isolation-probe archive from the [source gate procedure](source-runbook.md#reproduce-the-negative-experiment). Name the copy `isolation.tar`.

```sh
mkdir -p artifacts/s3-media
python3 scripts/source/stage-image.py --image seaweedfs artifacts/s3-media/seaweedfs.tar
python3 scripts/source/stage-image.py --image python artifacts/s3-media/client.tar
# Put isolation.tar in artifacts/s3-media before making the media manifest.
tar -cf artifacts/s3-media/repo.tar compose.storage.yaml config/seaweedfs \
    scripts/isolation tests/integration/seaweedfs
(cd artifacts/s3-media && sha256sum repo.tar isolation.tar seaweedfs.tar client.tar >SHA256SUMS)
xorriso -as mkisofs -quiet -r -J -o artifacts/s3-media.iso artifacts/s3-media
```

From the host, hold the single exclusive `/tmp/cdc-lab-vm-runtime.lock` for the entire guest lifetime. Boot a fresh disposable overlay of the [approved isolation guest](source-runbook.md#dedicated-vm-procedure-for-ticket-12) with QEMU `-smp 2 -m 2048 -nic none`, the read-only media, and a console. Start the pre-staged rootful Docker Engine using its local Unix socket. Use the containerd image store and iptables backend for both families. Run the following in the guest as root.

```sh
mkdir /mnt/s3-media /root/s3-trial
mount -o ro /dev/sr0 /mnt/s3-media
(cd /mnt/s3-media && sha256sum -c SHA256SUMS)
tar -xf /mnt/s3-media/repo.tar -C /root/s3-trial
for archive in isolation seaweedfs client; do
    timeout 95s docker --host unix:///var/run/docker.sock load -i "/mnt/s3-media/$archive.tar" || exit
done
cd /root/s3-trial
timeout -k 35s 320s bash tests/integration/seaweedfs/run.sh
```

Each run owns a fresh project, bridge, firewall rules, secrets, and named volume. The harness checks isolation before each start and destroys these resources at the end, including the disposable volume. Capture the output and power off the guest before releasing the lease. If teardown fails, keep the guest disconnected and discard the overlay. The preflight and service cap details are recorded in the experiment.

For integration, retain the same endpoint, bucket and per-role identity contract. Preserve the S3 gRPC firewall rule and test the actual bridge before admitting clients. The experimental runner owns and destroys its isolated project. Later tickets own the integration lifecycle and DuckLake-specific grants.
