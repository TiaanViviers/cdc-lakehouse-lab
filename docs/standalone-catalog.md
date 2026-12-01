# Standalone DuckLake catalog interface

Ticket [3.4 / #69](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/69)
provides the disposable Phase 3 catalog runtime. The
[catalog Compose group](../compose.catalog.yaml) joins the verified
[SeaweedFS group](seaweedfs-storage.md) under one project. Run them through the
[guarded lifecycle](../scripts/lake/run.sh) inside the disconnected guest.

| Interface | Value |
| --- | --- |
| Metadata | Stock PostgreSQL 16.16 at `lake-catalog:5432`, database `lake_catalog`, metadata schema `lake_meta`, DuckLake format 1.0 |
| Object data | `s3://lab-ducklake/` at `http://object-store:8333`, path style, SigV4, `us-east-1` |
| Compute | In-memory DuckDB 1.5.6 Linux amd64 wheel or CLI and signed staged builds of `ducklake`, `postgres_scanner` and `httpfs` |
| Logical SQL | `lake` attach alias. Each client has its own local connection and caches. |
| Identity | A per-project UUID from trusted private state, matched to `lake_control.dataset.catalog_id` and the exact bytes of `s3://lab-ducklake/_cdc_lab/catalog-id`. |
| Version handles | Pair the catalog UUID with the numeric `ducklake_snapshots('lake').snapshot_id`. Persist both when handing a snapshot to another client. |
| Physical persistence | Project-scoped `catalog-data` holds PGDATA. `object-data` holds SeaweedFS filer, master and volume state. Preserve both with the project's credentials and UUID through replacement. |
| Networking | Separate dual-stack internal bridges for catalog and objects. Each server is single-homed. The on-demand clients join both. No ports are published. |

The launch verifies both networks with the existing positive and negative
isolation controls and blocks SeaweedFS gRPC on both IP families. PostgreSQL
TCP accepts only the two SCRAM catalog roles in the catalog database.
`pg_isready` and the SeaweedFS loopback HTTP health check measure service
process readiness. The runner also checks the SeaweedFS master’s loopback
readiness and registered volume capacity. It waits the pinned version’s
15-second warmup after a preserved-volume start before admitting workloads.
An authenticated dual-endpoint client then checks dataset UUID,
readiness, DuckLake format and the exact stored data path. The guard probes the
S3 marker with the session's own credentials. The final `ATTACH` also enforces
the root, with path overrides, creation and migration disabled for normal
clients. There is no local data path or automatic extension fetch.

## Roles and bootstrap

| Identity | Access |
| --- | --- |
| PostgreSQL `postgres` | Local Unix socket peer access through the container's `postgres` OS account. Provisions roles, schemas and expected catalog identity in one SQL transaction. Its generated init password is mounted only into that container. TCP admin access is absent from HBA. |
| PostgreSQL `lake_writer` | CONNECT to the catalog DB, owner of `lake_meta` and DuckLake-created metadata there, SELECT on the protected control row. Schema ownership permits DuckLake metadata DDL and maintenance within that schema. |
| PostgreSQL `lake_reader` | CONNECT, USAGE on `lake_meta`, SELECT on existing DuckLake tables through writer-scoped default privileges, and SELECT on the protected control row. Reader sessions attach with `READ_ONLY`. |
| S3 `lake-bootstrap` | Admin for the lake and sibling denial-control bucket during provision. Retired by replacing the object-store container with its runtime identity file. |
| S3 `lake-writer` | Read, List and Write for the lake bucket, including delete and multipart. Can change objects in that bucket, including the namespace marker. |
| S3 `lake-reader` | Read and List for the lake bucket. |

The operator stages temporary secrets outside every client mount, in a private
directory. Each role's PostgreSQL password and S3 key pair pass over stdin to
its one-off container. S3 secrets are in memory and the PostgreSQL password
is process-local. The writer is trusted within the whole lake bucket and metadata
schema. The identity checks catch accidental cross-environment attachment or a
mismatched restore. A trusted writer can damage data and metadata. Managed
service security, TLS, adversarial writers and multi-tenant isolation require
separate validation.

Initial provisioning creates the two buckets and writes the object identity once.
DuckDB initializes `lake_meta` with an explicit data path and disabled migration.
The local operator marks the protected row ready after validation. Subsequent
`catalog_bootstrap` calls check the ready catalog using a reader. An existing
ready catalog with missing metadata or mismatched storage fails without
recreating either side. A failed first rollout is disposed of with its fresh
project.

## Use from 3.5–3.7

Pass a trusted shell scenario to the runner. It provisions one fresh lake, runs
the scenario in the guest shell and removes its project resources. Store any
scenario Python files beside that shell file. Clients see those files read-only
under `/scenario`. Keep secrets, generated input, and private material out of
the repository and scenario mounts. This is a trusted code interface.

```bash
# Inside the leased guest, with staged artifacts mounted read-only.
bash scripts/lake/run.sh /mnt/lake-media /root/lake-scenarios/load.sh

# In load.sh
catalog_python writer loader.py
printf '%s\n' "SELECT * FROM ducklake_snapshots('lake');" | catalog_cli reader
```

A Python scenario exposes `run(config)`. The runner supplies one role's
session config. Use the evaluated identity from `config["catalog_id"]` after
the guarded connection succeeds.

```python
from client import connect

def run(config):
    with connect(config) as con:
        rows = con.execute("SELECT snapshot_id FROM ducklake_snapshots('lake') ORDER BY 1").fetchall()
        print(config["catalog_id"], rows)
```

- **3.5** uses the writer and the 3.3 fixture contract, then a separate reader
  and a retained numeric snapshot. Normal attachment sets
  `DATA_INLINING_ROW_LIMIT 0`. Use bounded loads that produce files through
  DuckLake. The stock lifecycle starts with snapshot 0 and leaves lake tables
  to the scenario.
- **3.6** can run two `catalog_python` calls from the shell in parallel, then
  wait for both. Each client can open one guarded connection. A third process
  fails the slot guard. Put explicit barriers in the shared `/coord` tmpfs
  (1 MiB, 64 inodes, `$CATALOG_COORD_DIR` from the guest shell) and use bounded
  waits. Use that directory only for coordination signals. Use separate processes for PostgreSQL login switching because
  the scanner uses process-local libpq credentials. See the [transaction
  scenario and staging procedure](experiments/EXP-030-ducklake-transactions.md#procedure).
- **3.7** runs the [maintenance and recovery scenario](experiments/EXP-031-ducklake-maintenance-recovery.md#procedure-and-expected-results)
  against its own fresh catalog and bucket. The scenario uses the two client
  slots for attended fault barriers and `catalog_sample` for service peaks
  and disk thresholds. It protects the reserved `_cdc_lab/catalog-id` key
  during cleanup and verifies the catalog and object backup pair at a
  quiescent cut. Fresh runs generate a new UUID even when their numeric
  snapshots coincide.

Each Compose client is bounded to 40 seconds. `catalog_cli` accepts up to
64 KiB of SQL characters on stdin and uses CSV output without headers. Python
scenarios should keep query results, filesystem writes and request counts small.
The reusable runner enforces per-client cgroups and verifies the service
cgroups and allocated disk at checkpoints. Scenarios with higher write counts
should sample between bounded steps. The agreed total for two active clients
is 1.99 CPU cores of quota and 1,664 MiB across both servers and both clients. No
swap is allowed for those containers. See the experiment for per-service bounds.

## Stage and reproduce

Use the exact artifacts from [3.1 staging](../tests/integration/ducklake-artifacts/README.md)
and [3.2 staging](seaweedfs-storage.md#reproduce-the-disposable-trial). The
standalone runner expects the 3.1 wheel, CLI and four extension archives
(including its wrong-build control archive), `source.tar`, the 3.2
`isolation.tar`, `seaweedfs.tar` and its `client.tar` (Python
3.12.12-slim-bookworm). Reuse archived staging files when their hashes match.

On the staging host, prepare a private media directory containing those files.

```bash
tar -cf "$media/repo.tar" compose.catalog.yaml compose.storage.yaml \
    config/lake config/seaweedfs scripts/lake scripts/isolation \
    tests/integration/standalone-catalog tests/integration/ducklake-artifacts tests/integration/seaweedfs
(cd "$media" && sha256sum repo.tar source.tar isolation.tar seaweedfs.tar client.tar > SHA256SUMS)
xorriso -as mkisofs -quiet -r -J -o catalog.iso "$media"
```

Boot a fresh overlay of the approved guest under
`flock -x /tmp/cdc-lab-vm-runtime.lock` for the entire QEMU lifetime. Use
`-enable-kvm -smp 2 -m 2048 -nic none` and mount the ISO read-only. Use a
dedicated rootful Engine with the containerd image store and iptables in both
families. If the approved guest base carries Docker state, start its Engine
with a fresh data and exec root in the overlay, for example
`--data-root=/var/lib/cdc34-docker --exec-root=/run/cdc34-engine`. An occupied
container or volume inventory blocks the runner. Leave the base and old
volumes intact. Follow the existing [guest lease procedure](cdc-consumer.md).

```bash
mkdir /mnt/lake-media /root/catalog-trial
mount -o ro /dev/sr0 /mnt/lake-media
(cd /mnt/lake-media && sha256sum -c SHA256SUMS)
tar -xf /mnt/lake-media/repo.tar -C /root/catalog-trial
cd /root/catalog-trial
timeout -k 60s 510s bash scripts/lake/run.sh /mnt/lake-media \
    tests/integration/standalone-catalog/smoke.sh
```

Capture the redacted console output and command status. The expected result is
exact file-backed reads, denial controls and cleanup confirmation. On uncertain
cleanup, leave the firewall in place and power off under the same lease.
Unmount the ISO and power down before releasing the lock. The normal replacement
operation preserves volumes within a scenario. The outer lab run owns and
deletes its disposable volumes at the end.

## Handover to a transformation worker

Retain the catalog UUID, numeric input version, stream, generation, certified sequence and prefix digest with the run. Keep referenced objects and catalog versions available through retry and verification. Use the existing guarded client and verify both the catalog identity and a signed file read from the new process. Treat an expired cut, partial restore or failed identity check as a stopped run. The worker admission experiment is [4.3](../backlog/phase-4.md#43-verify-a-scheduled-worker-reads-a-certified-bronze-cut).
