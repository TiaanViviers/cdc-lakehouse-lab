# EXP-031 — Bounded DuckLake maintenance and recovery

- **Date** 2026-12-01 UTC
- **Status** Passed for the pinned, quiescent disposable fixture and scheduled faults
- **Research questions** R06, R07, R30, R31
- **Issue** [3.7 / #72](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/72)
- **Baseline** `3cb7589` from updated `main`, including the merged 3.5 and 3.6 experiments
- **Software** PostgreSQL 16.16, SeaweedFS 4.55, CPython 3.12.12, DuckDB 1.5.6 engine `069cc9f9b5` and signed Linux amd64 extensions `ducklake ac7595b0`, `postgres_scanner 318dabb` and `httpfs 4bc690d`. Catalog format 1.0. [Exact OCI and artifact pins](EXP-028-standalone-catalog.md#preconditions-and-verified-documentation)

## Hypothesis

An inline insert can flush to managed Parquet, and four bounded append files
can compact while current and historical rows remain exact. Expiring a single
designated snapshot and reconciling cleanup candidates against the remaining
snapshot references can reclaim its file and the superseded files. A quiescent
PostgreSQL archive and a byte-for-byte object backup at the same cut can
restore the lake. Losing one service or a writer before commit should either
refuse reads while the dependency is unavailable or preserve exact published
state after one bounded recovery.

## Preconditions and verified documentation

The [standalone runner](../standalone-catalog.md) owns the fresh catalog
UUID, PostgreSQL database and SeaweedFS volume and bucket in this guest.
The merged 3.5 loader populates the synthetic legacy Bronze scenario and the
merged reader checks receipt lineage, event and prefix digests, replayed rows
and reports. Maintenance changes only the separate `maintenance` schema in
the test lake and the disposable project during restore. This scope excludes
the shared fixture and historical catalog, real CDC, Windmill, AWS deployment
and legacy migration. [Bronze evidence](EXP-029-bronze-loader.md) · [Transaction evidence](EXP-030-ducklake-transactions.md)

On 2026-12-01 the pinned DuckLake source and upstream SQL tests confirmed
the scoped inlining option, scoped flush, file size and output count
arguments for compaction, explicit snapshot IDs for expiration, and dry-run
candidates for scheduled-file and orphan cleanup. The pinned orphan scan
considers Parquet and excludes files known to the catalog, including those
already scheduled for deletion. PostgreSQL 16 documents a consistent
database dump and the transactional restore of custom archives. The same
archive includes the two schemas and their ACLs. The project already holds
the required cluster roles. The object transfer uses signed LIST, GET, PUT
and DELETE. [Scoped inlining](https://github.com/duckdb/ducklake/blob/ac7595b0a1305bea3d4cfaca763b0ce964c763a2/src/functions/ducklake_set_option.cpp) · [Scoped flush tests](https://github.com/duckdb/ducklake/blob/ac7595b0a1305bea3d4cfaca763b0ce964c763a2/test/sql/data_inlining/data_inlining_flush_schema.test) · [Compaction](https://github.com/duckdb/ducklake/blob/ac7595b0a1305bea3d4cfaca763b0ce964c763a2/src/functions/ducklake_compaction_functions.cpp) · [Expiration tests](https://github.com/duckdb/ducklake/blob/ac7595b0a1305bea3d4cfaca763b0ce964c763a2/test/sql/compaction/expire_snapshots.test) · [Cleanup implementation](https://github.com/duckdb/ducklake/blob/ac7595b0a1305bea3d4cfaca763b0ce964c763a2/src/storage/ducklake_metadata_manager.cpp) · [PG16 pg_dump](https://www.postgresql.org/docs/16/app-pgdump.html) · [PG16 pg_restore](https://www.postgresql.org/docs/16/app-pgrestore.html) · [S3 listing](https://docs.aws.amazon.com/AmazonS3/latest/API/API_ListObjectsV2.html)

| Component | Limits recorded before fault injection |
| --- | --- |
| Guest | 2 vCPUs, 2,048 MiB, no NIC, read-only staged media, one exclusive `/tmp/cdc-lab-vm-runtime.lock` lease through poweroff. Both service bridges are internal and dual stack with unpublished ports and verified IPv4/IPv6 denials. |
| Catalog | 0.5 CPU, 384 MiB, 64 PIDs, 256 FDs, eight connections and five unreserved, up to four per login and two scanner connections per client. 32 MB shared buffers, 1 MB work memory, zero replication and parallel query workers. 192 MiB PGDATA stop and two 1 MiB rotating logs. |
| Object storage | 0.75 CPU, 512 MiB, 96 PIDs, 256 FDs, one Go processor. 96 MiB allocated-volume stop, 1 GiB free disk floor, two 2 MiB rotating logs. |
| Clients | Two slots at 0.37 CPU, 384 MiB, 64 PIDs and 128 FDs each, one DuckDB thread, one upload thread, 128 MB DuckDB memory and zero spill, no client logs. Total service and client quotas are 1.99 CPUs and 1,664 MiB. Zero container swap. The 1 MiB coordination mount holds only barrier signals. |
| Work and time | 32 snapshot IDs, 32 objects, 32 KiB per Parquet and 256 KiB per backup half. PostgreSQL connect/statement/lock 3/5/3 s. DuckDB HTTP 5 s and signed API 12 s with zero HTTP retries. One DuckLake metadata attempt per maintenance client and one explicit writer replay. Each barrier is 12 s, catalog dump and restore 15 s each, each client 40 s, each Docker command 50 s. A fault and verified recovery must fit within 60 s. Runner holds its existing bootstrap, storage warmup and 510 s outer plus 60 s cleanup bounds. |

## Procedure and expected results

1. Run `make help check BASE=origin/main`, `sh tests/repository-checks.sh`,
   `make test-unit`, `bash -n tests/integration/ducklake-maintenance/run.sh`
   and `python3 -m py_compile tests/integration/ducklake-maintenance/scenario.py`.
2. Use the [standalone staging procedure](../standalone-catalog.md#stage-and-reproduce)
   and bundle the runtime, Bronze fixture and maintenance scenario. Stage the
   versioned archives outside the guest.

   ```bash
   tar --exclude=__pycache__ -cf "$media/repo.tar" \
       compose.catalog.yaml compose.storage.yaml config/lake config/seaweedfs \
       scripts/bronze scripts/isolation scripts/lake scripts/source \
       tests/__init__.py tests/fixture_oracle.py tests/fixtures tests/unit/test_bronze_fixture.py \
       tests/integration/bronze-loader tests/integration/ducklake-artifacts \
       tests/integration/seaweedfs tests/integration/ducklake-maintenance
   (cd "$media" && sha256sum repo.tar source.tar isolation.tar seaweedfs.tar client.tar > SHA256SUMS)
   xorriso -as mkisofs -quiet -r -J -o ducklake-maintenance.iso "$media"
   ```

3. Hold the existing exclusive lease from before boot through guest poweroff.
   Use a fresh overlay of the approved guest, a fresh Docker data and exec
   root, and a read-only mount. Verify the archive hashes and run from the
   extracted repository as root under the guarded lifecycle.

   ```bash
   (cd /mnt/lake-media && sha256sum -c SHA256SUMS)
   timeout -k 60s 510s bash scripts/lake/run.sh /mnt/lake-media \
       tests/integration/ducklake-maintenance/run.sh </dev/null
   ```

4. Require independent reads of exact current and retained Bronze and probe
   values. Compare PostgreSQL inline counts before and after flush, then
   verify four current small files and two at the retained cut. Require
   compaction to produce one file per visible cut, backed by one shared
   object. After testing the designated expirable payload, expire that
   version alone with a dry run first. Require its exact numeric-version
   read to fail while the original S3 inventory is still present.
5. Reconcile key names and sizes against file references across every
   retained snapshot. Require both cleanup dry runs to match their separate
   allowlists. Delete a controlled untracked Parquet and scheduled old
   Parquet using the native DuckLake calls. Read the surviving objects
   through signed S3 GET and compare every reachable byte with the inventory
   taken immediately before cleanup.
6. Send SIGKILL to PostgreSQL before a cold attach, to SeaweedFS after a new
   reader attaches and before its Parquet scan, and to a writer after it
   reads its staged row and before COMMIT. Require the unaffected service
   to respond in the service failure cases, check the expected refusal,
   then confirm exact cold reads and digests. Reconcile the killed writer
   before one replay and verify exactly one new snapshot and row.
7. While writers are quiescent, capture both catalog schemas with
   `pg_dump --format=custom` and detach object bytes into the client
   tmpfs. Advance only the disposable probe by one file-backed snapshot.
   Clear the manifest-checked data keys and restore exact object bytes
   from the detached copy. A cold read with the newer catalog and older
   objects must fail even though the catalog identity agrees. Remove both
   disposable schemas, prove the attachment now fails, and restore both
   schemas with `pg_restore --single-transaction --exit-on-error`. Require
   independent reads and matching catalog and object fingerprints at the
   original cut. Require runner teardown and power down under the lease.

## Actual observations

The first project, `dl34-20f197`, passed the inline, flush, compaction,
expiration and cleanup checks. After the catalog SIGKILL, S3 still returned
the identity marker and the PostgreSQL scanner rejected attachment with
`Unable to connect to Postgres` and a Docker DNS failure. The original
harness matched a different wording and exited 1. Teardown passed and the
guest powered down. The next revision recognized the pinned scanner's
connection-error prefix and required the catalog endpoint in the message.

The second project, `dl34-2d25c9`, started at 13:19:42 UTC with catalog
UUID `7d7c29b2-8be0-4196-bde8-cc74eff2a06a` on Linux 6.8.0-147-generic,
Docker Engine 29.1.3 and Compose 2.40.3. The staged repository archive
SHA-256 was `b2ecf8507285c76678189ca4fe60b16cb46fdf0ad27fa02bf93dc4f95145a59e`.
Archive, OCI and extension checks passed. Both IPv4/IPv6 bridges passed
positive and negative preflights. Host paths timed out, the off-bridge,
LAN and VPN paths were unreachable, delegated DNS was denied, and ports
were unpublished.

| Checkpoint | Tip | Inline rows in PG | Catalog file rows | Scheduled files | S3 keys including marker | S3 bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Inline insert | 13 | 2 | 10 | 0 | 11 | 33,246 |
| Flush | 14 | 0 | 11 | 0 | 12 | 34,096 |
| Small-file appends | 18 | 0 | 15 | 0 | 16 | 35,827 |
| Compaction | 19 | 0 | 12 | 4 | 17 | 36,518 |
| Before expiration | 21 | 0 | 13 | 4 | 18 | 37,012 |
| After expiration | 21 | 0 | 12 | 5 | 18 | 37,012 |
| After cleanup | 21 | 0 | 12 | 0 | 13 | 34,787 |
| Backup cut | 22 | 1 | 12 | 0 | 13 | 34,787 |

- Flush placed the two inline rows in one 850-byte Parquet file and the
  independent reader recovered the same null, Unicode and signed values.
  Compaction replaced four inputs with one 691-byte Parquet. Retained
  snapshot 16 still showed only its first two small rows. Current showed
  all four. The two query digests were identical before and after compaction.
- Only snapshot 20 was removed. Its dedicated row had matched before
  expiration, then a numeric query for 20 returned
  `No snapshot found at version 20`. The S3 inventory SHA-256 stayed the
  same through expiration. Cleanup removed the four compacted input
  objects, the expired snapshot's single object and a separately seeded
  Parquet copy. The controlled orphan returned signed HTTP 404
  `NoSuchKey`. All 12 retained-reachable Parquet digests matched, and the
  bucket identity marker remained intact.
- PostgreSQL failed cold attachment while the reader could retrieve the
  signed S3 marker. PostgreSQL logged crash recovery and redo after
  restart. Exact read recovery took 14 s from the fault cut.
- A reader attached before the SeaweedFS SIGKILL. PostgreSQL still returned
  snapshot 21, and a Parquet scan failed with an HTTP GET hostname error
  from the object endpoint. The cold reread after SeaweedFS topology
  readiness and the 15 s warmup finished at 40 s. Across both service
  faults, all catalog fingerprints and object bytes matched the post-cleanup state.
- The active writer reported the staged row in its uncommitted view at
  snapshot 21. The operator observed SIGKILL exit 137 and verified the
  exact pre-commit catalog, payload and S3 hashes with another reader.
  One explicit replay published snapshot 22 and one new inline row.
  The full pre-commit kill and retry check took 12 s.
- The matched backup held a 38,949-byte PostgreSQL archive and 34,787
  object bytes across 13 keys at snapshot 22. The backup manifest includes
  the identity marker. Clearing the data keys left that marker alone in
  the bucket. Re-uploaded Parquet matched the original bytes. Snapshot 23
  shared the same UUID but referenced one missing file. Signed GET returned
  HTTP 404 `NoSuchKey` and DuckDB refused the current payload with HTTP
  404. The retained read at 22 still returned the exact four small rows.
- With both schemas dropped, the cold reader reported that
  `lake_control.dataset` did not exist. Transactional restore returned tip
  22 with matching fingerprints for all 30 catalog tables and matching
  signed GET hashes for every object. It took 14 s from starting object
  rehydration through verification, including the deliberate mismatch
  and schema-loss controls. Independent readers matched all ten Bronze
  batch cuts, current Bronze and the ten surviving probe versions
  (12–19, 21 and 22). Snapshot 20 still failed.
- Minimum free disk was 1,693,112 KiB. Peak sampled allocation was
  48,008 KiB for PGDATA and 396 KiB for SeaweedFS. Sampled cgroup memory
  peaks were 129,441,792 bytes for PostgreSQL, 252,391,424 for SeaweedFS and
  55,832,576 for the largest probe client. The largest sampled cumulative
  CPU counters within a cgroup lifetime were 6,586,118 µs for PostgreSQL,
  3,453,249 µs for SeaweedFS and 1,782,587 µs for a client. The writer
  showed zero OOM events before the operator killed it. The run
  returned 0, verified cleanup of containers, named volumes, bridges,
  firewall rules and private state, and powered down under the lease.

Offline validation passed with host CPython 3.12.3. The unit suite ran 68
tests, the repository-check regression ran five, and the shell syntax and
Python compilation checks passed. An offline pinned-wheel SQL smoke also
observed two inlined rows, a two-row flush, four compaction inputs and
one output, and expiration of a single numeric ID in a temporary local
DuckLake. The disconnected guest supplied the PostgreSQL and S3 evidence.

## Evidence artifacts

The [trusted shell scenario](../../tests/integration/ducklake-maintenance/run.sh)
and [Python probe](../../tests/integration/ducklake-maintenance/scenario.py)
record snapshot IDs, per-object sizes and SHA-256, exact payload digests,
catalog table counts and fingerprints, failure boundaries and cgroup samples.
The [guest observations](evidence/EXP-031-guest-observations.txt) preserve
the selected console records and [file checksum](evidence/EXP-031.sha256).
The PostgreSQL archive, object bodies and temporary credentials stayed in
the disposable runtime.

## Interpretation and limitations

Explicit expiration changes time-travel availability immediately. Physical
cleanup is separate. The test uses exact dry-run allowlists while
writers and other readers are quiescent. A matching UUID confirms the
namespace, while a matched backup also requires the catalog cut and its
referenced object bytes. The experiment validated that additional
boundary through snapshot IDs, complete inventories and cold payload reads.

The recovery test deliberately rewinds an isolated probe insertion to the
quiescent backup cut. Backups share one guest failure domain. Object bytes
remain in a bounded client tmpfs and the catalog archive is in the runner's
private guest work directory. The restore reuses the project’s PostgreSQL
roles and storage identity. Crash-consistent cross-service backup during
live writes, host or volume loss, relocation to a new data root, loss after
COMMIT acknowledgement and throughput at production scale are open.

## Follow-up action

Use the reviewed 3.7 harness and 3.6 evidence during the [3.8 gate](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/73).
