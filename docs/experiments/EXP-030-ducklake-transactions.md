# EXP-030 — Independent DuckLake transaction visibility

- **Date** 2026-12-01 UTC
- **Research IDs** R09, R15, R30
- **Status** Passed in two fresh disconnected guests, including the final harness.
- **Issue** [3.6 / #71](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/71)
- **Baseline and branch** Offline development began at `a3c51d0`. Both guest runs used merged 3.5 at `de4ec08` from `origin/main`. The final harness was `26fd530` on `research/3.6-transaction-visibility`.
- **Guest software** Linux 6.8.0-147-generic, Docker Engine 29.1.3 and Compose 2.40.3+ds1-0ubuntu1~24.04.1.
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
| Shared signals | At most 14 empty files in the 1 MiB, 64-inode coordination tmpfs. Each wait times out in 12 s. Each client has a 40 s deadline and each Docker command a 50 s deadline. |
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

   The transaction-only entry point is `tests/integration/ducklake-transactions/run.sh`.
   It seeds its own probe tables and takes the numeric starting snapshot from
   PostgreSQL. The `Transaction` observations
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

### Integrated guest runs

The first project `dl34-2f680f` passed at the original harness revision.
The evidence review identified two unused writer markers. The final harness
removed them and passed again in project `dl34-2cf584`, started at
12:43:49 UTC under catalog UUID `d5511c27-e5d0-4695-a387-84e278e425f7`.
The final repository bundle SHA-256 was
`6d7c84bb5b85429a0711ff3b3062f4ffeb0312bcc9e8355caecea78eede443cb`.
All archive checks passed. Both bridges passed positive and negative
preflight controls. Host IPv4 and IPv6 access timed out, and off-bridge,
LAN and VPN paths were unreachable with delegated DNS denied. Services had
unpublished ports and client access to SeaweedFS gRPC timed out in both
address families.

| Check | Observed result in the final run |
| --- | --- |
| Baseline and commit | Bronze ended at snapshot 11. The probe seeded balances `[(1, 100), (2, 200)]` and entries `[(1, 10), (2, 20)]` at 12. A reader starting after the first table update saw the seed rows. A second transaction held that view for 3.009 s across commit and the cold read. Snapshot 13 held balances `[(1, 125), (2, 200)]` and entries `[(1, 10), (3, 30)]`. The cold and released readers saw those exact rows. |
| Rollback | The writer read its staged update, delete and insert. The held reader stayed on 13 for 3.122 s across rollback and the cold read. The cold and released readers also saw 13 with the exact committed rows. Rollback added no snapshot. |
| Disjoint writers | Both staged writes on 13 before A committed. B continued to read 13 with its own pending insert after A published 14. B then published 15. The retained views had balance 3 at 300 cents and entry 4 at 40 cents, each from its own commit and each present once in 15. |
| Overlap and replay | Both writers updated balance 1 from 125 at snapshot 15. A committed 132 at 16. B's commit returned a DuckLake `TransactionException` reporting that another transaction had deleted from the conflicting data. At 16 its companion entry 5 was absent. One replay from 16 committed snapshot 17 with balances `[(1, 143), (2, 200), (3, 300)]` and entries `[(1, 10), (3, 30), (4, 40), (5, 50)]`. |
| Permissions | A signed S3 marker GET returned HTTP 200 and exact identity bytes with the PostgreSQL password deliberately invalid. The catalog rejected that login. The intended reader could read the lake and query direct PostgreSQL metadata. DuckLake rejected an UPDATE as read-only, PostgreSQL denied metadata DELETE and CREATE TABLE, and S3 denied overwrite and delete of a referenced Parquet with HTTP 403 `AccessDenied`. The signed range GET returned HTTP 206 and exact `PAR1` from that 336-byte object. |
| History and Bronze | The cold reader verified both tables at every probe snapshot, 12–17. DuckLake changesets and direct PostgreSQL returned the same six tagged commits. The legacy Bronze checks before and after agreed at receipt snapshot 11, with 26 deliveries, 22 unique events, certified transaction 6, and identical wire and logical prefix digests and exact replay rows. |
| Resource and lifecycle | Final allocated volumes were 47,968 KiB for PostgreSQL and 344 KiB for S3, with 1,693,660 KiB free. Cgroup memory peaks were 128,860,160 bytes for PostgreSQL, 259,809,280 bytes for the runtime object store and 50,515,968 bytes for the largest sampled client. The final catalog and object-service CPU counters were 5,403,978 and 3,023,840 µs. The runner verified teardown, returned 0 and the guest powered down under the lock. |

The disjoint outcome records commit order and exact rows. The internal metadata attempt count remains unobserved at the SQL interface.

## Evidence artifacts

The [guest transaction timeline](evidence/EXP-030-transaction-timeline.jsonl)
contains 107 redacted records across 14 independent client containers. The
post-run audit matched all 14 signals to waits in distinct containers,
checked the reader overlap and committed IDs, and verified the exact final
rows. It also checked the signed HTTP outcomes and the cleanup and poweroff
markers in the console.

## Interpretation and limitations

The barriers impose a reproducible commit order with overlapping writer
transactions. The evidence covers visibility and no lost updates for these
scheduled writes in one DuckLake catalog. Throughput, general serializability,
ambiguous commits and physical orphan cleanup remain open. Retry is limited to an explicit
conflict and requires a fresh read of the winning state. Unknown failures
stop the run.

A lake snapshot represents the set of effects committed by that lake
transaction. Completeness of a source transaction or source prefix depends
on upstream change capture, delivery and explicit completion evidence.
The Bronze reader validates the synthetic prefix contract separately.

## Follow-up

Use the retained cuts and bounded lifecycle in the 3.7 maintenance and
recovery experiment and repeat the approved subgate during 3.8.
