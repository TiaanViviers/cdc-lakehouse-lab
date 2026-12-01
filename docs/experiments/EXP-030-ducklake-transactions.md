# EXP-030 — Independent DuckLake transaction visibility

- **Date** 2026-12-01 UTC
- **Research IDs** R09, R15, R30
- **Status** Offline checks passed. Integrated evidence pending the 3.5 merge.
- **Issue** [3.6 / #71](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/71)
- **Baseline and branch** `a3c51d0` from updated `origin/main`, `research/3.6-transaction-visibility`
- **Pins** Stock PostgreSQL 16.16-bookworm, SeaweedFS 4.55, CPython 3.12.12-slim-bookworm, DuckDB 1.5.6 engine `069cc9f9b5`, catalog format 1.0 and signed Linux amd64 builds `ducklake ac7595b0`, `postgres_scanner 318dabb` and `httpfs 4bc690d`. [Archive and image provenance](EXP-028-standalone-catalog.md#preconditions-and-verified-documentation)

## Hypothesis

A separate reader can hold a snapshot across a writer's two-table update
while fresh readers see the complete committed state. A rollback keeps both
tables at the prior state. Two disjoint writers can preserve both effects
despite starting from the same snapshot. An overlapping same-row update
fails at commit and one deliberate replay from the winner's snapshot applies
both increments and exactly one companion insert.

## Preconditions

**Verified documentation, 2026-12-01.** DuckLake documents transaction-level
snapshot isolation, one snapshot per data-changing commit, numeric
`AT (VERSION => …)` and a bounded metadata retry setting. The pinned
implementation checks commit conflicts against newer snapshot changes and
detects competing deletions in an underlying data file. The harness uses
`ducklake_current_snapshot` and `ducklake_set_commit_message`, both present
in the pin. [Transactions](https://ducklake.select/docs/stable/duckdb/advanced_features/transactions) · [Conflict resolution](https://ducklake.select/docs/stable/duckdb/advanced_features/conflict_resolution) · [Snapshots](https://ducklake.select/docs/stable/duckdb/usage/snapshots) · [Pinned conflict and retry implementation](https://github.com/duckdb/ducklake/blob/ac7595b0a1305bea3d4cfaca763b0ce964c763a2/src/storage/ducklake_transaction_state.cpp)

**Scope.** Probe tables are `lake.tx_probe.balances` and `lake.tx_probe.entries`.
The integrated scenario first appends the reviewed 3.5 legacy fixture and
compares its retained and current reader output before and after the probes.
Windmill, real CDC, AWS deployment and legacy catalog migration are outside
the experiment.

Use one disposable project in the approved 2-vCPU, 2,048 MiB, no-NIC guest.
Hold the exclusive lease through shutdown. The runner prints the bounds
before service startup and checks the actual bridges, unpublished ports,
resource limits and volume allocation.

| Component | Bounds |
| --- | --- |
| PostgreSQL | 0.5 CPU, 384 MiB, 64 PIDs, 256 FDs, eight connections with five unreserved, four per login and two scanner connections per client. 32 MB shared buffers, 1 MB work memory, zero replication and parallel query workers. 192 MiB allocated PGDATA stop. Two 1 MiB rotating logs. |
| SeaweedFS | 0.75 CPU, 512 MiB, 96 PIDs, 256 FDs, one Go processor. 96 MiB allocated volume stop and 1 GiB minimum free. Two 2 MiB rotating logs. |
| Clients | Two slots each at 0.37 CPU, 384 MiB, 64 PIDs and 128 FDs. One query thread, one upload thread, 128 MB DuckDB memory, zero spill and no client logging. Combined service and client quota of 1.99 CPU and 1,664 MiB. All containers have zero swap. |
| Shared signals | At most 16 empty files in the 1 MiB, 64-inode coordination tmpfs. Each wait times out in 12 s. Each client has a 40 s deadline and each Docker command a 50 s deadline. |
| Timeouts and retries | PostgreSQL connect/statement/lock 3/5/3 s. DuckDB HTTP 5 s and signed requests 12 s, both with zero HTTP retries. Two DuckLake metadata attempts with 100 ms configured retry wait for concurrent writer sessions. One application replay after the recognized overlap error. The runner allows 75 s per bridge check, 95 s per image load, 25 storage readiness polls with 1 s per loopback request and a 15 s preserved-volume warmup. The outer project has 510 s plus 60 s for cleanup. |

## Procedure

1. Run the offline checks at the repository root with CPython 3.12.3.

   ```bash
   make check
   make test-unit
   bash -n tests/integration/ducklake-transactions/run.sh
   bash -n tests/integration/ducklake-transactions/integrated.sh
   ```

2. After 3.5 merges, follow the [catalog staging and guest runbook](../standalone-catalog.md#stage-and-reproduce)
   with the same verified archives. Use the 3.5 repository bundle paths and
   add the transaction scenario.

   ```bash
   tar --exclude=__pycache__ -cf "$media/repo.tar" \
       compose.catalog.yaml compose.storage.yaml config/lake config/seaweedfs \
       scripts/bronze scripts/isolation scripts/lake scripts/source \
       tests/__init__.py tests/fixture_oracle.py tests/fixtures tests/unit/test_bronze_fixture.py \
       tests/integration/bronze-loader tests/integration/ducklake-artifacts \
       tests/integration/ducklake-transactions tests/integration/seaweedfs
   (cd "$media" && sha256sum repo.tar source.tar isolation.tar seaweedfs.tar client.tar > SHA256SUMS)
   xorriso -as mkisofs -quiet -r -J -o ducklake-transactions.iso "$media"
   ```

3. Hold `flock -x /tmp/cdc-lab-vm-runtime.lock` for the entire QEMU
   lifetime. Verify the read-only archive checksums and run from the extracted
   repository in a fresh guest overlay with a fresh Docker data and exec root.

   ```bash
   timeout -k 60s 510s bash scripts/lake/run.sh /mnt/lake-media \
       tests/integration/ducklake-transactions/integrated.sh </dev/null
   ```

   The transaction-only scenario is `tests/integration/ducklake-transactions/run.sh`
   for a disposable project that already has its required fixture. The numeric
   starting snapshot comes from PostgreSQL. The `Transaction` observations
   carry guest monotonic nanoseconds and container identity for correlation
   across processes.

4. Verify the exact rows at each checkpoint and inspect the DuckLake and
   direct PostgreSQL commit history. Compare successful and denied requests
   with the same scoped roles. Require verified teardown, unmount the media
   and power down under the lease.

## Expected results

| Phase | Expected evidence |
| --- | --- |
| Multi-table commit | A reader starting after the first table update sees both seed tables. A second read transaction pins both tables before commit and keeps that view while a cold process sees the new rows in both. Release and reread shows the new snapshot. Balance 1 changes from 100 to 125 cents, entry 2 is deleted and entry 3 is added. |
| Rollback | The writer sees its staged balance of −999 cents, removal of entry 1 and new entry 99. Held and fresh readers keep the preceding committed rows. No new snapshot contains these values. |
| Disjoint writers | Both writers stage their append against the same snapshot before A commits. B still sees its own staged rows and the prior state of A's table. B commits next. Both rows occur exactly once in the retained views where they belong. |
| Overlapping writers | Both writers stage an update of balance 1 before A commits. A commits +7 cents. B's failed commit leaves balance 1 at 132 cents and publishes no companion entry. A fresh transaction checks that state, applies +11 cents and inserts entry 5 once. Balance 1 ends at 143 cents. |
| Permission boundaries | Signed S3 GET with exact identity bytes succeeds before the bad PostgreSQL password is denied. Reader attachment and direct PostgreSQL SELECT succeed. Logical writes, direct metadata DML and DDL, and S3 overwrite and delete of a referenced file fail at their respective boundaries. |
| History | The six tagged commits appear at consecutive IDs after the starting snapshot. Independent retained reads cover both tables at each ID. The before/after Bronze reader checks agree. |

## Actual observations

- `make check`, `make test-unit` and syntax checks passed offline. The 68
  unit tests include detection of partial, missing and duplicate rows,
  duplicate and missing barriers, and unexpected failure classifications.
- The archive SHA-256 checks passed. An offline smoke loaded the signed
  DuckLake extension into the pinned CPython 3.12 wheel, then exercised the
  same SQL, barriers and row checks with multiple connections in one process
  and a temporary local DuckLake and Parquet directory. It produced six
  expected commits from snapshot 0, rejected the overlap and finished with
  the exact 143-cent balance and single companion row. PostgreSQL,
  SeaweedFS, independent containers, and role denials require guest evidence.

## Evidence artifacts

The harness emits one JSON line per meaningful transaction step. It records
the exact two-table rows, snapshot IDs, barriers and bounded diagnostics.
The guest console also carries both bridge checks, signed HTTP status and
the runner's resource samples.

## Interpretation and limitations

The barriers impose a reproducible commit order with overlapping writer
transactions. The experiment can establish visibility and no lost updates
for these scheduled writes in one DuckLake catalog. It does not measure
throughput or prove general serializability, safety of ambiguous commit
retries, or physical orphan cleanup. Retry is limited to an explicit
conflict and requires a fresh read of the winning state. Unknown failures
stop the run.

A lake snapshot represents the set of effects committed by that lake
transaction. Completeness of a source transaction or source prefix depends
on upstream change capture, delivery and explicit completion evidence.
The Bronze reader validates the synthetic prefix contract separately.

## Follow-up

Use the retained cuts and bounded lifecycle in the 3.7 maintenance and
recovery experiment and repeat the approved subgate during 3.8.
