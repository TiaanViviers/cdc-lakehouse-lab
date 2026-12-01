# EXP-029 — Exact append-only Bronze in standalone DuckLake

- **Date** 2026-12-01 UTC
- **Research IDs** R06, R07, R09, R13, R15, R32
- **Status** Passed for the bounded v1 Bronze fixture and fresh legacy replay
- **Issue** [3.5 / #70](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/70)
- **Baseline and branch** `a3c51d0` from updated `origin/main`, `feature/3.5-bronze-loader`
- **Guest software** Linux 6.8.0-147-generic, Docker Engine 29.1.3 and Compose 2.40.3+ds1-0ubuntu1~24.04.1. Stock PostgreSQL 16.16-bookworm, SeaweedFS 4.55, CPython 3.12.12-slim-bookworm and DuckDB 1.5.6 engine `069cc9f9b5`. Signed Linux amd64 builds `ducklake ac7595b0`, `postgres_scanner 318dabb` and `httpfs 4bc690d`, with DuckLake catalog format 1.0. [Pinned OCI and extension provenance](EXP-028-standalone-catalog.md#preconditions-and-verified-documentation)

## Hypothesis

A designated embedded DuckDB writer can append the reviewed synthetic deliveries
exactly with commit-scoped lineage. An independent reader can reconstruct the same
complete logical checkpoints from retained snapshots while duplicates and
incomplete groups remain physically observable. A cold client needs PostgreSQL
catalog metadata and access to the referenced Parquet in SeaweedFS.

## Preconditions and verified documentation

Use the [standalone runbook](../standalone-catalog.md) and
[fixture contract](../bronze-ingestion-contract.md). Stage immutable archives
outside the disconnected guest. The repository bundle in this run had SHA-256
`022ff8a1461088dd6b683d412698d2ab4cf876e84398ab9e6ca73f5f9b32d7d4`.
Verified product documentation on 2026-12-01 specifies transaction-scoped
DuckLake commit messages, numeric `AT (VERSION => …)` queries and
snapshot-specific file listings. The object protocol defines signed
`ListObjectsV2` and `GetObject` with byte ranges. The pinned guest run verifies
these calls against format 1.0 and SeaweedFS 4.55. [DuckLake snapshots](https://ducklake.select/docs/stable/duckdb/usage/snapshots) · [Time travel](https://ducklake.select/docs/stable/duckdb/usage/time_travel) · [File metadata](https://ducklake.select/docs/stable/duckdb/metadata/list_files) · [S3 list](https://docs.aws.amazon.com/AmazonS3/latest/API/API_ListObjectsV2.html) · [S3 GET](https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetObject.html)

The two fresh projects ran sequentially inside one approved 2-vCPU,
2,048 MiB, no-NIC guest under the exclusive runtime lease. Both used the
same IPv4/IPv6 bridge preflight, unpublished ports, scoped roles, startup
readiness gates and fail-closed teardown as 3.4. These bounds were inherited
and printed before execution.

| Component | Bounds |
| --- | --- |
| PostgreSQL | 0.5 CPU, 384 MiB, 64 PIDs, 256 FDs, eight connections with five unreserved and four per login. 32 MB shared buffers, 1 MB work memory, zero replication and parallel query workers. 192 MiB allocated PGDATA stop. Two 1 MiB rotating logs. |
| SeaweedFS | 0.75 CPU, 512 MiB, 96 PIDs, 256 FDs, one Go processor. 96 MiB allocated-volume stop, 1 GiB minimum free. Two 2 MiB rotating logs. |
| Client | One active client at a time in this scenario. Each has 0.37 CPU, 384 MiB, 64 PIDs, 128 FDs, two scanner connections, 128 MB DuckDB memory, zero spill, one query and one upload thread, and client logging disabled. All containers have zero swap. |
| Deadlines | PostgreSQL connect/statement/lock 3/5/3 s. DuckDB HTTP 5 s and signed API 12 s with zero HTTP retries. 40 s per client, 50 s per Docker command, 75 s per bridge preflight, 95 s per image load. 25 master readiness polls with 1 s per HTTP operation and a 15 s warmup on preserved-volume starts. 510 s per project with 60 s cleanup grace. |

## Procedure and expected results

1. Follow the [standalone staging procedure](../standalone-catalog.md#stage-and-reproduce)
   with the same versioned artifacts. Include the Bronze loader, oracle and
   scenario in the repository bundle.

   ```bash
   tar --exclude=__pycache__ -cf "$media/repo.tar" \
       compose.catalog.yaml compose.storage.yaml config/lake config/seaweedfs \
       scripts/bronze scripts/isolation scripts/lake scripts/source \
       tests/__init__.py tests/fixture_oracle.py tests/fixtures tests/unit/test_bronze_fixture.py \
       tests/integration/bronze-loader tests/integration/seaweedfs tests/integration/ducklake-artifacts
   (cd "$media" && sha256sum repo.tar source.tar isolation.tar seaweedfs.tar client.tar > SHA256SUMS)
   xorriso -as mkisofs -quiet -r -J -o bronze.iso "$media"
   ```

2. Hold `flock -x /tmp/cdc-lab-vm-runtime.lock` from before starting QEMU
   until it has powered down. Use a fresh overlay, a fresh Docker data and
   exec root, and the exact guest envelope and read-only mount procedure
   from the runbook. From the extracted repository inside the guest, run the
   full scenario, require exit 0, then run the fresh legacy replay and
   require exit 0. Wait for the teardown message after each project.

   ```bash
   timeout -k 60s 510s bash scripts/lake/run.sh /mnt/lake-media \
       tests/integration/bronze-loader/run.sh </dev/null
   BRONZE_TRIAL=replay timeout -k 60s 510s bash scripts/lake/run.sh /mnt/lake-media \
       tests/integration/bronze-loader/run.sh </dev/null
   ```

3. Require one matching receipt per accepted append, exact canonical deliveries,
   the ordered logical prefix, all four keyed relations and both customer
   report rows in a separate reader. Fields, types, images and ordering are
   compared with the published fixture and the independently declared event
   groups and checkpoints. Reopen historical cuts after later appends, and
   test the latest view without a version clause. Require conflicting retries
   and a physical delivery gap to leave the snapshot unchanged.
4. Compare historical and current file references to the complete signed
   bucket listing. Require exact file lengths and matching SHA-256 from
   writer and reader full GETs and from independently fetched ranges.
   Compare the selected direct Parquet rows to the expected batch. Start
   another cold reader, replace only its S3 secret, require HTTP 403 on both
   Bronze payload queries and query the authenticated catalog again.
5. Unmount the ISO and shut down the guest under the lease. On the staging
   host, run the comparison against the captured console. Expect distinct
   catalog identities and identical legacy receipt fields and cuts after
   removing the catalog-specific identities and snapshot numbers.

   ```bash
   python3 tests/integration/bronze-loader/compare-runs.py /path/to/guest-console.log
   ```

## Actual observations

The full project `dl34-11819c` started at 10:02:49 UTC under catalog UUID
`4eb85f6d-fb40-4172-94d7-1d3303ffc089`. The fresh replay project
`dl34-7abb12` started at 10:05:26 UTC under
`952afb8b-e5c4-4d62-a280-e05bb60301aa`. Both passed archive and extension
verification and both bridge preflights. Host IPv4/IPv6 timed out, off-bridge,
LAN and VPN traffic were unreachable, and delegated DNS failed with working
positive controls. Catalog and S3 service ports were unpublished. The
SeaweedFS private gRPC port timed out in both IP families.

| Legacy batch | Snapshot | Deliveries | Unique events | Certified transaction | Exact checkpoint |
| --- | ---: | ---: | ---: | ---: | --- |
| S00 | 2 | 8 | 8 | 0 | S00 |
| S01 | 3 | 10 | 10 | 1 | S01 |
| S02 | 4 | 12 | 12 | 2 | S02 |
| S03 | 5 | 14 | 14 | 3 | S03 |
| S04 early marker | 6 | 16 | 16 | 3 | S03 |
| Complete S05-A ahead of gap | 7 | 18 | 18 | 3 | S03 |
| S04 ordinal 3 | 8 | 19 | 19 | 3 | S03 |
| S04 ordinal 2 closes gap | 9 | 20 | 20 | 5 | S05-A |
| S05-B | 10 | 22 | 22 | 6 | S05 |
| S06 duplicate deliveries | 11 | 26 | 22 | 6 | S06 |

The full run compared 31 retained snapshots across five fixture generations
and five current views. It verified exact S04 in the S05-B-abort schedule,
S04 rollback exclusion, S05-A before B, B-abort and a baseline with zero
payments. The repeated-key transaction retained both item 101 changes from
4 to 6 to 5 in order. Its final reports had 1,900 and 500 cents.

The final legacy wire SHA-256 was
`61beb3b9f772b7d42087408f272b451cf9b44c1b906ece30aa876df6a2257742`.
The logical prefix SHA-256 was
`f22e8c035a2b27134ed88f53221597903ce8f4f66efa3ff48e1cdf7a94a9eea0`
at snapshot 7 and
`d36f5edf12c93be6c9f70ddd30f6cb2e8d8db06ed7e750acf7030b906bdc6a1a`
at snapshots 10 and 11. Counts of 26 deliveries and 22 unique events at
snapshot 11 reflect deliberate S04 row and marker redelivery.

The last writer committed and exited 75 before reporting its receipt. A new
writer recovered the exact receipt from snapshot 11 with no session commit.
The changed retry, conflicting marker and skipped physical sequence were
rejected. The independent current read confirmed the same 26 deliveries and
exact S06. Fresh replay matched all ten legacy receipts and all 11 legacy
cuts including the current view. The offline suite also checks incomplete
baseline, missing marker or ordinal, wrong counts/digests, unknown versions,
and a reordered same-key transaction.

The historical metadata listed six Parquet references with no delete files.
The current legacy version listed those six plus four more. Signed
`ListObjectsV2` returned exactly those ten path/size pairs and the identity
marker. The selected objects returned full GET 200 and two exact 206 ranges
each. The concatenated ranges reproduced the full-object digests and the
cold reader matched all columns and rows directly in both files.

| Selected batch | Snapshot | Bytes | Object SHA-256 |
| --- | ---: | ---: | --- |
| S05-A ahead of gap | 7 | 3,329 | `5f433bdcbb7fce289566924a7b2853e7e76057ecba02efe1ece480e0d890e1aa` |
| S06 replay | 11 | 3,553 | `0eb4e78114a1840506224597423735fbf972db31e472490313076c76a372e2fe` |

With the unprovisioned S3 key, signed GET returned 403 `InvalidAccessKeyId`
for both objects. DuckDB returned HTTP 403 on both file-backed value queries.
PostgreSQL returned the expected UUID and ready row before and after the
failures, and the DuckLake snapshot receipts and file references remained
readable.

The greatest sampled allocations across both projects were 48,032 KiB for
PGDATA and 416 KiB for objects, with at least 1,693,504 KiB free. Sampled memory
and PID peaks were 129,609,728 bytes and 17 PIDs for PostgreSQL,
226,033,664 bytes and 15 PIDs for SeaweedFS, and 51,859,456 bytes and
42 PIDs for a client. Both project commands exited 0. Teardown verified
removal of disposable containers, volumes, bridges, rules and private state.
The guest powered down under the lock.

## Evidence artifacts

- [Redacted console excerpt with batch receipts and exact cut evidence](evidence/EXP-029-guest-observations.txt)
- [Evidence checksum](evidence/EXP-029.sha256)
- [Loader](../../scripts/bronze/load.py) and [guest scenario](../../tests/integration/bronze-loader/run.sh)

The host checks passed with CPython 3.12.3. `make check BASE=origin/main`,
`make test-unit` (65 tests), `sh tests/repository-checks.sh` (five cases),
shell syntax checks, Python compilation, replay comparison and checksum
verification completed successfully.

## Interpretation and open questions

The DuckLake commit binds the physical batch and its lineage. A usable
synthetic cut also requires the fixture's complete contiguous prefix.
Snapshot 7 durably exposed later deliveries while the certified business state
stayed at S03. Retained snapshots support exact replay within the configured
window. Keep the snapshot receipts and referenced objects together during that
window. Snapshot expiration, interrupted writes before commit, matched restore
and competing writers have separate Phase 3 experiments. Continuous-source
completeness and production sizing remain open. Phase 4 owns Silver and Gold
publication. The integrated M3 gate requires the later transaction and recovery
evidence.
