# EXP-032 — Standalone Phase 3 gate

- **Date** 2026-12-01 UTC
- **Status** M3 pending maintainer review
- **Issue** [3.8 / #73](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/73)
- **Research questions** R06, R07, R09, R13, R15, R16, R29–R32
- **Operator** Codex
- **Baseline** `9596900` from updated `main`, branch `research/3.8-standalone-gate`
- **Pins** Linux amd64, PostgreSQL 16.16-bookworm, SeaweedFS 4.55, CPython 3.12.12-slim-bookworm, DuckDB 1.5.6 engine `069cc9f9b5`, catalog format 1.0, signed extensions `ducklake ac7595b0`, `postgres_scanner 318dabb` and `httpfs 4bc690d`. [OCI and catalog pins](EXP-028-standalone-catalog.md) · [DuckDB artifact hashes](../../tests/integration/ducklake-artifacts/SHA256SUMS)

## Hypothesis

Two isolated bootstraps of the same standalone stack should produce identical
legacy Bronze event histories, certified prefixes and exact replay states.
Separate DuckDB processes should read managed Parquet at the named cuts.
Scheduled concurrent transactions and maintenance faults should preserve
published state or reject queries at the expected dependency boundary.

## Preconditions and verified documentation

Use the approved guest base with a fresh overlay, no NIC, 2 vCPUs and
2,048 MiB RAM. Hold the same exclusive `/tmp/cdc-lab-vm-runtime.lock`
from before each guest launch through verified poweroff. Stage all images
and artifacts on the host. The guest requires a fresh rootful Docker daemon
data and exec root, read-only media, no default route in either address
family, two internal bridges and unpublished service ports. The scope
covers synthetic Bronze and disposable catalogs only. Windmill, real CDC,
AWS deployment and legacy migration are outside the gate.

Documentation reviewed on 2026-12-01 confirms explicit numeric version reads
and expiration of historical versions in DuckLake, and single-transaction,
exit-on-error archive restore in PostgreSQL 16. Build-specific semantics,
image selection and object API references are indexed below. [DuckLake time travel](https://ducklake.select/docs/stable/duckdb/usage/time_travel) · [PostgreSQL 16 pg_restore](https://www.postgresql.org/docs/16/app-pgrestore.html)

| Component | Bounds before execution |
| --- | --- |
| Catalog | 0.5 CPU, 384 MiB, 64 PIDs, 256 FDs, 8 connections (5 unreserved), 4 per login, 32 MB shared buffers, 1 MB work memory, no replication or parallel query workers, 192 MiB PGDATA stop, two 1 MiB logs. PostgreSQL connect/statement/lock limits 3/5/3 s. |
| SeaweedFS | 0.75 CPU, 512 MiB, 96 PIDs, 256 FDs, one Go processor, 96 MiB allocated volume stop, two 2 MiB logs, 25 readiness polls at up to 1 s per HTTP operation, 15 s preserved-volume warmup. |
| Clients | Two slots at 0.37 CPU and 384 MiB each, 64 PIDs and 128 FDs each, two scanner connections per process, one DuckDB and one upload thread, 128 MB DuckDB memory, zero spill, no client log driver. Total service and client quotas 1.99 CPUs and 1,664 MiB, no container swap. Coordination tmpfs 1 MiB / 64 inodes. |
| Deadlines | Minimum 1 GiB guest disk free, 510 s outer timeout with 60 s cleanup grace, 75 s per bridge preflight, 95 s per image load, 50 s per Docker command, 40 s per client. DuckDB HTTP timeout 5 s, signed API timeout 12 s, zero HTTP retries. |
| Fault and race scenarios | Maintenance permits 32 snapshots and 32 keys, 32 KiB per Parquet, 256 KiB per backup half, 12 s barriers, 15 s per dump or restore, one metadata attempt, one explicit writer replay and 60 s recovery per fault. Transaction barriers are 12 s, with `ducklake_max_retry_count = 2`, a 100 ms retry wait and one explicit replay on the known conflict. |

## Procedure and reviewer walkthrough

1. Review the linked experiments and verify their recorded evidence hashes.
   From the gate worktree generate the deterministic legacy fixture twice.
   Compare both byte streams and check the 26-delivery digest against the
   committed oracle. Certify the old held prefix, then certify the full
   stream. The offline snapshot labels below belong to that scratch trial.

   ```bash
   scratch=$(mktemp -d)
   PYTHONHASHSEED=0 python3 -m scripts.bronze.generate legacy > "$scratch/legacy.jsonl"
   PYTHONHASHSEED=919 python3 -m scripts.bronze.generate legacy > "$scratch/replay.jsonl"
   cmp "$scratch/legacy.jsonl" "$scratch/replay.jsonl"
   sha256sum "$scratch/legacy.jsonl"
   head -n 18 "$scratch/legacy.jsonl" > "$scratch/held.jsonl"
   python3 -m scripts.bronze.verify legacy "$scratch/held.jsonl" --catalog-id offline-fixture --snapshot-id 6
   python3 -m scripts.bronze.verify legacy "$scratch/legacy.jsonl" --catalog-id offline-fixture --snapshot-id 10
   ```

2. Use [standalone staging](../standalone-catalog.md#stage-and-reproduce)
   with the archived source, isolation, SeaweedFS and Python images and
   exact CLI, wheel and extension files. The combined bundle is:

   ```bash
   tar --exclude=__pycache__ -cf "$media/repo.tar" \
       compose.catalog.yaml compose.storage.yaml config/{lake,seaweedfs} \
       scripts/{bronze,lake,isolation,source} tests/{__init__.py,fixture_oracle.py,fixtures} \
       tests/unit/test_bronze_fixture.py \
       tests/integration/{bronze-loader,ducklake-maintenance,ducklake-transactions,seaweedfs,ducklake-artifacts,standalone-gate}
   (cd "$media" && sha256sum repo.tar source.tar isolation.tar seaweedfs.tar client.tar > SHA256SUMS)
   xorriso -as mkisofs -quiet -r -J -o standalone-gate.iso "$media"
   ```

3. Twice in sequence, boot a new overlay under the exclusive lock with
   `-enable-kvm -smp 2 -m 2048 -nic none`. Mount the same ISO read-only at
   `/mnt/lake-media`, verify `sha256sum -c SHA256SUMS` from the mount, and
   extract `repo.tar` into a new guest directory. Start the dedicated Docker
   daemon with `--data-root=/var/lib/cdc38-docker --exec-root=/run/cdc38-engine`.
   From the extracted repository run:

   ```bash
   timeout -k 60s 510s bash scripts/lake/run.sh /mnt/lake-media \
       tests/integration/standalone-gate/run.sh </dev/null
   ```

   Record the result and verified teardown, then unmount and power off before
   releasing the lease. An isolation failure, timeout, breached bound, or
   missing cleanup marker blocks the run. Preserve the console and retain
   isolation through poweroff if cleanup is uncertain.

4. Follow `Batch` to `Cut` by catalog UUID, batch ID and numeric snapshot
   ID. The writer commits each batch and its receipt. A simulated lost
   acknowledgement after the last commit must recover its receipt without
   another commit. The cold reader checks receipt fields, exact ordered wire
   payloads, event identity, certified transaction prefix, keyed rows and
   report values. The reader uses `AT (VERSION => n)` for retained queries
   and the live table for its current check. For the legacy fixture this
   is an append-only history including duplicate deliveries.

5. Follow `Object digest` from the catalog file path to the signed S3 GET
   and ranges. The separate reader calls `read_parquet` on that S3 URI and
   compares every selected file column to the corresponding batch. This
   strict bucket-list comparison runs immediately after Bronze bootstrap,
   before the maintenance and transaction schemas add objects. Invalid
   S3 credentials must cause HTTP 403 on both historical and current payload
   queries while the PostgreSQL receipt metadata remains readable.
   The catalog attach disables inlining for Bronze and the client disables
   the external file cache. Its read-only mounts hold staged libraries,
   code and fixture inputs. Clients reach the managed objects through the
   checked S3 root with signed credentials.
   [Client settings](../../scripts/lake/client.py) · [Compose mounts](../../compose.catalog.yaml)

6. Follow the maintenance inventory, PostgreSQL table fingerprints, signals,
   failure boundaries and recovery timings. The harness flushes two inline
   rows, compacts small files, expires one designated snapshot, reconciles
   cleanup allowlists and restores a matched backup. Observe PostgreSQL and
   S3 SIGKILL, pre-commit writer SIGKILL, and independent re-reads. Maintenance
   runs before transaction probes to stay inside its original inventory
   envelope. Compare the `Cut` records after restore and after transactions.

7. Follow the transaction barrier timeline. Compare the held and cold reader
   rows across commit and rollback, then follow both disjoint writers, the
   overlap conflict, and the single replay. Verify exact retained probe rows
   and the direct PostgreSQL commit list. Check catalog login, metadata/DuckLake
   mutation and S3 mutation denials in the same runtime.

8. Compare the initial receipts and reader passes across the two redacted
   excerpts. The extra reads after restore and transactions are recorded
   separately within each guest excerpt.

   ```bash
   for run in A B; do
       awk '/^Bronze fixture equality/ {exit} /^(Batch|Cut) /' \
           "docs/experiments/evidence/EXP-032-run-$run.txt"
   done > "$scratch/initial-reads.txt"
   python3 tests/integration/bronze-loader/compare-runs.py "$scratch/initial-reads.txt"
   sha256sum -c docs/experiments/evidence/EXP-032.sha256
   ```

## Evidence index

| Ticket | Evidence reviewed | Interface and verification |
| --- | --- | --- |
| 3.1 | [EXP-025](EXP-025-standalone-ducklake-artifacts.md) · [observations](evidence/EXP-025-observations.txt) | Artifact build identity, format 1.0, local artifact baseline and wrong-build control. |
| 3.2 | [EXP-026](EXP-026-seaweedfs-object-operations.md) · [observations](evidence/EXP-026-guest-observations.txt) | Signed storage operations, scoped principals, multipart and preserved-volume replacement. |
| 3.3 | [EXP-027](EXP-027-bronze-fixture.md) · [oracle digests](../../tests/fixtures/bronze_v1/sha256.json) | Offline determinism, exact ordered delivery and certified-prefix replay. |
| 3.4 | [EXP-028](EXP-028-standalone-catalog.md) · [observations](evidence/EXP-028-guest-observations.txt) | Disposable catalog, scoped roles, identity guards, read-only clients and service replacement. |
| 3.5 | [EXP-029](EXP-029-bronze-loader.md) · [observations](evidence/EXP-029-guest-observations.txt) | Independent legacy replay, variant fixtures, lost acknowledgement, signed file reads and S3 refusal. |
| 3.6 | [EXP-030](EXP-030-ducklake-transactions.md) · [timeline](evidence/EXP-030-transaction-timeline.jsonl) | Held and fresh readers, multi-table commit/rollback, disjoint writers, overlap conflict and replay. |
| 3.7 | [EXP-031](EXP-031-ducklake-maintenance-recovery.md) · [observations](evidence/EXP-031-guest-observations.txt) | Inline/flush, compact, expiration/cleanup, quiescent restore and bounded faults. |
| 3.8 | [Integrated scenario](../../tests/integration/standalone-gate/run.sh) | Both fresh runs repeat the legacy baseline, strict object checks, maintenance and transaction harnesses. |

## Expected results

Each guest must pass preflight and all runtime assertions, with a distinct
project and catalog UUID. The ten ordered retained Bronze cuts, the current
legacy view and all ten receipts must agree between fresh runs after scoping
the local snapshot IDs to the corresponding UUID. Maintenance must prove
recovery of exact read results within each declared deadline and transaction
probes must prove exact published table contents under the specified overlap.
Both runs must return 0, verify cleanup and power down under the lock.

## Actual observations

The preliminary project `dl34-ca2530` reached matched restore, passed the
transaction assertions, and read exact Bronze again. It then exited 1
at the cold Bronze S3 listing assertion after maintenance and transaction
objects had been created in the same bucket. The writer's selected GETs
had succeeded. The guest verified cleanup and powered down. The corrected
sequence invokes the existing strict object checks while the bucket contains
only Bronze and the identity marker. The two gate runs use fresh overlays
and the corrected bundle. The preliminary repository archive hash was
`91d6d454275ef27395a57d5d001014730f7ac30e43afa389d0c10624b48eda8b`.
The preliminary serial log recorded `AssertionError`, verified teardown,
`GATE_RESULT=1` and kernel powerdown in that order.

### Fresh gate runs

Both runs used repository bundle
`8da7aac9f485b1ba775bc48e8326e99f2b56fa71c850770e248189d95877a803`.
The evidence headers record the four image archive hashes and the guest logs
show the OCI and client-artifact checks. Both guests ran Ubuntu 24.04.5,
Linux 6.8.0-147-generic, Docker Engine 29.1.3 and Compose 2.40.3. Each
started from a new overlay and empty container and volume inventory.

| Run | Start UTC | Project | Catalog UUID | Evidence |
| --- | --- | --- | --- | --- |
| A | 13:52:28 | `dl34-72d14b` | `b87909d0-e263-4bf9-9a5a-5bb93ef55812` | [Run A](evidence/EXP-032-run-A.txt) |
| B | 13:57:47 | `dl34-9c46c9` | `3aafd799-06f8-45dd-9ced-727ba6675290` | [Run B](evidence/EXP-032-run-B.txt) |

Use the UUID in the run row with the alias and snapshot below. Both projects
used stream `synthetic-relational-v1` and generation `v1-seed42-legacy`.

| Alias | Receipt batch | A version | B version | Deliveries / unique | Certified transaction | Exact report cents for customers 1 and 2 |
| --- | --- | ---: | ---: | --- | ---: | --- |
| Baseline | `S00` | 2 | 2 | 8 / 8 | 0 | 600, 500 |
| Held before gap closes | `S05-A-ahead-of-gap` | 7 | 7 | 18 / 18 | 3 | 900, 500 |
| Later retained | `S06-replay` | 11 | 11 | 26 / 22 | 6 | 1,600, 500 |

The final legacy delivery SHA-256 was
`61beb3b9f772b7d42087408f272b451cf9b44c1b906ece30aa876df6a2257742`
and the final certified prefix SHA-256 was
`d36f5edf12c93be6c9f70ddd30f6cb2e8d8db06ed7e750acf7030b906bdc6a1a`.
The cold reader used the receipt version for each retained query. Its
current query checked the live Bronze stream after later probe commits.
The existing fresh-run comparator matched all ten batch receipts and eleven
initial cuts. Within each guest all eleven reread cuts also matched after
restore and after transaction tests. Signed object reads verified the
3,329-byte file first seen at version 7 and the 3,553-byte file first
seen at version 11, including direct comparisons of their records.

| M3 criterion | Result in both corrected runs |
| --- | --- |
| Pinned fresh bootstrap and isolation | Passed. Archive and extension hashes verified and OCI index/platform members checked. Two dual-stack bridges passed positive witnesses and failed host, off-bridge, LAN, VPN and delegated DNS paths as intended. Ports stayed unpublished and the private S3 gRPC port timed out in both families. |
| Roles and file-backed reads | Passed. Strict signed LIST matched ten managed Bronze objects and the identity marker. Full and range reads matched sizes, digests and exact batch rows. Invalid S3 access blocked current and retained reads while catalog metadata stayed available. Valid S3 with invalid PostgreSQL credentials still received a catalog denial. The read-only role could read data and metadata but could not mutate them in DuckLake, PostgreSQL or S3. |
| Fixture lineage and versioned equality | Passed. All legacy payloads, ordered deliveries, event IDs, keyed replay state and reports matched. The early marker and ahead-of-gap deliveries held the certified prefix at S03. Lost-ack retry recovered the existing receipt with no extra commit. |
| Transaction isolation and atomicity | Passed. The seed at 23 was visible to the held reader across the two-table commit at 24. Rollback created no snapshot. Disjoint writes published at 25 and 26. The overlap winner published 132 cents at 27 and the rejected writer left no entry 5. One replay published 143 cents and one entry 5 at 28. Cold readers verified all six retained probe versions. |
| Maintenance and exact recovery | Passed. Two inline rows flushed to Parquet, then four small files compacted into one without changing either read result. Version 20 alone expired. Guarded cleanup removed five scheduled files and the controlled orphan, preserving all reachable bytes. The snapshot 22 catalog and 13 S3 keys totaling 34,787 bytes were restored as a matched pair. A same-UUID snapshot 23 paired with the older objects failed at the missing Parquet. The cold restore reader rechecked all surviving probe cuts and exact Bronze. |
| Bounded faults, resources and teardown | Passed. PostgreSQL redo, the S3 outage after attach, pre-commit writer exit 137 and recovery timings are in both excerpts. Both returned 0 and verified removal of containers, volumes, bridges, rules and private state before kernel powerdown and lease release. |
| Milestone sign-off | Pending. Maintainer review of both runs and 3.1–3.7 evidence is required. |

| Observation | A | B |
| --- | ---: | ---: |
| PostgreSQL / SeaweedFS / writer recovery, seconds | 14 / 36 / 13 | 15 / 36 / 13 |
| Matched restore, seconds | 14 | 14 |
| Minimum free disk, KiB | 1,692,724 | 1,692,708 |
| Peak allocated PGDATA / object volume, KiB | 48,104 / 412 | 48,104 / 416 |
| Sampled peak memory of PostgreSQL / SeaweedFS / largest client, bytes | 129,630,208 / 223,227,904 / 56,995,840 | 128,184,320 / 232,050,688 / 57,454,592 |
| Highest sampled cumulative CPU within a cgroup lifetime, same order, µs | 6,560,673 / 4,060,058 / 1,900,476 | 7,124,381 / 4,098,489 / 1,809,660 |

The runner used PGDATA and object-volume thresholds and the 1 GiB disk
floor as hard stop checks. The samples describe this bounded fixture.
PostgreSQL logs, the DuckLake snapshot and file table fingerprints, and
the signed S3 inventories are preserved in each excerpt. The matched
backup archive and object bodies were disposable guest state.

### Required checks

Host CPython 3.12.3 ran `make test-unit` with 68 passing tests.
`make help check BASE=origin/main`, `sh tests/repository-checks.sh`
(five regression checks), shell syntax, Python compilation and evidence
checksums passed. Offline fixture regeneration and both offline prefix
verifications matched the oracle. The timeline audit found 14 distinct
transaction clients and matched 14 signals to waits across distinct
clients in each guest. [Evidence checksums](evidence/EXP-032.sha256)

## Interpretation and limitations

Both corrected runs satisfied the technical criteria above. M3 remains
pending until the maintainer reviews both runs and the linked sub-experiments. The alternate Bronze generations, catalog sentinel
and direct multipart trial remain evidenced by their individual experiments.
The fault model is scheduled service and client interruption in a disposable
guest, with a quiescent matched backup in the same failure domain. General
serializability, host loss, production performance and continuous-source
cutoffs remain unverified.

## Follow-up action

Review [issue #73](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/73)
and this evidence before recording the milestone decision.
