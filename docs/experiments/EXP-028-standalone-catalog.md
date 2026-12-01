# EXP-028 — Standalone PostgreSQL DuckLake catalog

- **Date** 2026-12-01 UTC
- **Status** Passed for the standalone catalog and sentinel
- **Research IDs** R06, R09, R15, R29
- **Issue** [3.4 / #69](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/69)
- **Baseline and branch** `a1f4388` from `origin/main`, `feature/3.4-standalone-catalog`
- **Pins** PostgreSQL 16.16-bookworm, SeaweedFS 4.55, CPython 3.12.12-slim-bookworm, DuckDB 1.5.6 engine `069cc9f9b5` and signed Linux amd64 extensions `ducklake ac7595b0`, `postgres_scanner 318dabb`, `httpfs 4bc690d`.

## Hypothesis

Fresh stock PostgreSQL can persist a format 1.0 DuckLake catalog for separate
DuckDB writer and reader processes. Independent clients can read the same
file-backed records from SeaweedFS after both service containers are replaced.
Role credentials, matching dataset identity and the configured object root are
required before exposing the attachment to a scenario.

## Preconditions and verified documentation

Use the merged [3.1 pins](EXP-025-standalone-ducklake-artifacts.md), [3.2
storage profile and scoped principals](EXP-026-seaweedfs-object-operations.md)
and a two-row sentinel outside the Bronze contract. The [3.3 fixture](EXP-027-bronze-fixture.md)
remains the input for ticket 3.5. Use a fresh overlay of the approved guest,
2 vCPUs, 2048 MiB, no NIC, rootful Docker with containerd and both iptables
families. Stage media on the host and hold the exclusive runtime lock through
poweroff.

**Verified documentation, 2026-12-01.** At the pinned build, the initializer
creates format 1.0 and compares a supplied data path to the stored path when
overrides are disabled. The catalog query uses the format 1.0 metadata
columns from the pinned source. DuckDB exposes an explicit path-style S3
secret with an endpoint and scope. PostgreSQL HBA uses the first matching
record and rejects unmatched access. Default privileges apply to objects
created by the specified role. Compose provides the resource, logging and
mount controls used in the two service files. [Pinned initializer](https://github.com/duckdb/ducklake/blob/ac7595b0a1305bea3d4cfaca763b0ce964c763a2/src/storage/ducklake_initializer.cpp) · [Pinned metadata schema](https://github.com/duckdb/ducklake/blob/ac7595b0a1305bea3d4cfaca763b0ce964c763a2/src/storage/ducklake_metadata_manager.cpp) · [DuckDB 1.5 S3 configuration](https://duckdb.org/docs/1.5/core_extensions/httpfs/s3api) · [PG16 HBA](https://www.postgresql.org/docs/16/auth-pg-hba-conf.html) · [PG16 default privileges](https://www.postgresql.org/docs/16/sql-alterdefaultprivileges.html) · [Compose services](https://docs.docker.com/reference/compose-file/services/)

| Component | Bounds set before execution |
| --- | --- |
| Catalog | 0.5 CPU, 384 MiB/no swap, 64 PIDs, 256 FDs, eight connections of which five are unreserved, four per login, 32 MB shared buffers, 1 MB work memory, no replication or parallel query workers. 8 MiB WAL segments and 16/32 MB min/max WAL targets. 192 MiB allocated PGDATA stop threshold. Two 1 MiB rotated logs. |
| SeaweedFS | Existing 3.2 service, 0.75 CPU, 512 MiB/no swap, 96 PIDs, 256 FDs, one Go processor, 96 MiB allocated object-volume stop threshold, minimum 1 GiB free. Two 2 MiB rotated logs. |
| Client | 0.37 CPU, 384 MiB/no swap, 64 PIDs, 128 FDs, one DuckDB execution thread and one upload thread. Two scanner connections, 128 MB DuckDB memory and zero spill. No client log driver. Two client slots with total running service and client quotas of 1.99 CPU and 1664 MiB. Shared coordination tmpfs limited to 1 MiB and 64 inodes. |
| Deadlines | 3/5/3 s PostgreSQL connect/statement/lock. 5 s DuckDB HTTP timeout, no retries. Signed API requests 12 s, no retries. 40 s per client, 50 s per Docker command, 75 s per bridge preflight, 95 s per image load, 25 loopback master/topology readiness polls with 1 s per HTTP operation, 15 s warmup for each preserved-volume start, 510 s outer deadline with 60 s for cleanup. |

## Procedure and expected results

1. Assemble the [read-only media and fresh guest](../standalone-catalog.md#stage-and-reproduce).
   Verify archive hashes, the PostgreSQL, Python and SeaweedFS OCI indexes and
   Linux amd64 members, and the signed extension builds. Require IPv4, IPv6,
   DNS and namespace denial controls with positive witnesses on both bridges.
2. Run `timeout -k 60s 510s bash scripts/lake/run.sh /mnt/lake-media
   tests/integration/standalone-catalog/smoke.sh`. Provision local roles and
   the protected identity row, create buckets, retire the S3 administrator
   and initialize DuckLake. The separately started writer commits two
   sentinel records in one transaction.
3. Check ordered rows in separate cold CLI and Python readers and historical
   Python reads at snapshot 1. Resolve the file through DuckLake metadata,
   then independently fetch it through S3. Check authenticated range bytes,
   Parquet signatures and SHA-256. Compare rows, snapshot IDs, file digest
   and direct PostgreSQL metadata across bootstrap and both container
   replacements.
4. Prove PostgreSQL authentication denial, S3 signature denial, mismatched
   catalog identity and data root, mismatched object identity, a mismatched
   stored metadata path, and PostgreSQL/S3 mutation denial for the reader.
   Require the unauthorized client SQL to remain unexecuted. Check that the
   server runs only `plpgsql` and has zero replication slots or publications.
5. Confirm the runner removes its containers, volumes, bridges, firewall rules
   and secrets. Power down the guest under the lease.

## Actual observations

| Earlier guest attempts | Observation and correction |
| --- | --- |
| 1 | The fresh-inventory guard rejected inherited Docker volume records. The next run used a fresh daemon data and exec root in the overlay. |
| 2 | DuckDB's Python connection rejected HTTP and S3 settings passed before loading httpfs. Load the signed extension first, then apply its settings. Both bridges had passed preflight and both services had become healthy. |
| 3 | Compose 2.40.3 rounded a 0.375 client CPU request up to 0.38. The effective cgroup check stopped the client before work. The revised per-client value of 0.37 keeps the combined ceiling below 2 cores. |
| 4 | The scoped S3 bootstrap succeeded and the retired credential returned HTTP 403. DuckDB's first GET of the identity object through the service name timed out. |
| 5 | An explicit IPv4 transport resolved the marker and initialized the catalog. DuckDB's first Parquet PUT timed out with that address too. |
| 6 | A signed stdlib GET of the marker timed out after the gateway health check and a successful HTTP 403 control. The failure also occurs outside DuckDB. |
| 7 | A signed GET and the alternate built-in HTTP transport attached successfully. The first Parquet PUT still failed. SeaweedFS logs showed repeated Raft `Not current leader`, warmup lookup misses and delayed volume registration. The next run gates on the loopback master readiness and registered volume capacity, then allows the 15-second write warmup after each replacement. It returns to the default DuckDB transport and service DNS. |

SeaweedFS 4.55 documents separate master liveness and readiness in source.
The volume assignment handler applies a three-heartbeat warmup when a new
leader starts with existing volumes. This applies to the tested replacement
path, so a gateway HTTP 200 alone is an insufficient admission signal.
[Master handlers](https://github.com/seaweedfs/seaweedfs/blob/4.55/weed/server/master_server.go) · [Volume assignment gate](https://github.com/seaweedfs/seaweedfs/blob/4.55/weed/server/master_grpc_server_assign.go) · [Topology warmup](https://github.com/seaweedfs/seaweedfs/blob/4.55/weed/topology/topology.go)

**Passed on attempt 8.** Project `dl34-c0e92f` started at 09:20:41 UTC on
Linux 6.8.0-147-generic, Docker Engine 29.1.3 and Compose
2.40.3+ds1-0ubuntu1~24.04.1. OCI transfer checks and all 3.1 artifact hashes
passed. The repository bundle SHA-256 was
`bab9b72257c663f9acd796f35ee07c4166815d25c019189e7f2f642654307552`.

| Check | Observed result |
| --- | --- |
| Isolation | Checks passed on both actual IPv4/IPv6 bridges before each start. Peer DNS and TCP, host listener, LAN and VPN controls returned their markers from permitted paths. Workload paths to host IPv4 and IPv6 timed out, off-bridge and VPN paths were unreachable, and delegated DNS failed. Service ports were unpublished and S3 gRPC timed out from clients on both families. |
| Storage readiness | Master and capacity probes succeeded on polls 1, 7 and 14. Both preserved-volume starts completed the 15-second warmup. The retired S3 bootstrap identity received HTTP 403 `InvalidAccessKeyId`. |
| Catalog identity and ownership | PostgreSQL reported `160016`, database `lake_catalog`, OID `16384`, only `plpgsql` installed, and zero slots/publications. DuckLake format was `1.0` at `s3://lab-ducklake/`. `postgres` owned the control schema and `lake_writer` owned the DuckLake schema. Both logins had a four-connection limit and no superuser, create-DB, create-role or replication attributes. |
| Exact independent reads | Both cold engines returned `(17, 'catalog-smoke', 2600)` and `(23, 'sentinel', -105)`. Python also checked those exact rows at version 1. The single referenced Parquet was 494 bytes with SHA-256 `babb6d052da138bcd2b73858089cb59f1f88d9d4f8cf2fee46265cf05168e33f`. Signed GET and listing returned 200, range returned 206 and the exact four `PAR1` bytes. The listing held the identity marker and the referenced Parquet. |
| Fail-closed controls | PostgreSQL rejected the bad password. DuckDB reported HTTP 403 for the bad S3 signature. The CLI rejected an unexpected catalog UUID, unexpected root, incorrect object identity and independently corrupted stored DuckLake root before running the candidate query. The reader was denied DuckLake mutation, direct PostgreSQL DML/DDL and control-row updates, S3 overwrite/delete and sibling access. |
| Idempotence and persistence | Repeat bootstrap made no snapshot or metadata changes. After replacing both containers, the same project-scoped named volumes returned the same PostgreSQL system ID and database OID, catalog UUID, role and format rows, snapshot IDs 0 and 1, file reference and Parquet digest. |
| Limits and teardown | The greatest sampled PGDATA allocation was 47,848 KiB and the object volume was 288 KiB. Docker retained at least 1,694,148 KiB free. Sampled peaks were 127,496,192 bytes/13 PIDs for PostgreSQL, 172,773,376 bytes/14 PIDs for SeaweedFS and 43,106,304 bytes/42 PIDs for the observed Python reader. The harness exited 0, confirmed cleanup, and the guest powered down under the lease. |

## Evidence artifacts

The [runbook](../standalone-catalog.md) identifies the exact inputs and
repeatable procedure. The [acceptance scenario](../../tests/integration/standalone-catalog/smoke.sh)
and [Python oracle](../../tests/integration/standalone-catalog/smoke.py)
enforce the exact values and denial modes. The [redacted console excerpt](evidence/EXP-028-guest-observations.txt)
and [checksum](evidence/EXP-028.sha256) record the startup failure and successful
run. Raw runtime artifacts, credentials and volumes stay outside Git.

`make help check BASE=origin/main`, `make test-unit` (65 cases),
`sh tests/repository-checks.sh` (five cases), shell syntax checks,
Python compilation and the evidence checksum passed.

## Interpretation and open questions

The scope is the standalone PostgreSQL metadata, SeaweedFS objects and
independent DuckDB compute path. Concurrency semantics, fixture parity at
retained cuts, compaction and matched backup/recovery are the work of 3.5–3.7.
The small sentinel and authenticated replacement do not establish performance,
high availability or a production security boundary. The distinct Phase 3
M3 gate requires review under 3.8.
