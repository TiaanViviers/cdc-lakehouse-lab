# Phase 3 standalone shared-lake strategy

**Decision.** Create a fresh, disposable PostgreSQL DuckLake catalog and S3-compatible data root. Embedded DuckDB appends the synthetic event fixture through DuckLake. A fresh independent process attaches to the same catalog and reads its referenced Parquet. The historical DuckPipe catalog and media stay intact. [ADR-004](decisions/ADR-004-standalone-lakehouse-after-negative-cdc.md) · [Draft backlog and M3 gate](../backlog/phase-3.md)

## Candidate pins and documented support

Checked on **2026-12-01**, targeting Linux amd64 and CPython 3.12.3. Upstream's compatibility calendar associates DuckDB 1.5.2 with DuckLake format 1.0, and the 1.5 documentation covers DuckLake 1.0. Select DuckDB **1.5.6 / DuckLake format 1.0** as the candidate. The shipped DuckLake build resolves to source commit `ac7595b0a1305bea3d4cfaca763b0ce964c763a2`, whose initializer creates format 1.0 and checks migration explicitly. DuckDB **2.0.1** with a 1.1-capable extension is a possible separately reviewed comparison. PostgreSQL catalog documentation lists PostgreSQL **12+** and an existing database. Reuse the stock **16.16-bookworm** image on a separate volume and database as the candidate. Serving and worker compatibility need their own proofs. [Pinned initializer](https://github.com/duckdb/ducklake/blob/ac7595b0a1305bea3d4cfaca763b0ce964c763a2/src/storage/ducklake_initializer.cpp) · [Release calendar](https://ducklake.select/release_calendar) · [DuckDB 1.5 documentation](https://duckdb.org/docs/1.5/core_extensions/ducklake) · [PostgreSQL catalog installation](https://ducklake.select/docs/stable/duckdb/installation) · [1.1 upgrade rules](https://ducklake.select/docs/stable/duckdb/migrations/upgrading_to_ducklake_1_1) · [Image index pins](compatibility-matrix.md#image-provenance)

| Artifact | Verified availability / SHA-256 |
| --- | --- |
| DuckDB 1.5.6 Linux amd64 CLI | Published release metadata, `6e89deac1ebbc36eed0291caf8b567b030c7b86ac35998f71854e22b3c5d5e2f`. [Release assets](https://github.com/duckdb/duckdb/releases/tag/v1.5.6) |
| DuckDB 1.5.6 CPython 3.12 Linux x86-64 wheel | Published PyPI manylinux 2.26/2.28 wheel metadata, `bc9619ed7d4ffa117b5155d84b44794366bb6635178d78ed5e13a6024845c757`. [Artifact metadata](https://pypi.org/pypi/duckdb/1.5.6/json) |
| `ducklake` | Downloaded gzip `38da09c6a8949ff41fdd711d677d5d877f24d93fca5d33e15590f046a86d1214`, footer build `ac7595b0`. [Artifact](https://extensions.duckdb.org/v1.5.6/linux_amd64/ducklake.duckdb_extension.gz) |
| `postgres_scanner` | Downloaded gzip `f3720b2c67f770b1060f39d01c7b0127ef9135bc045e7f1dbb82de472664e544`, footer build `318dabb`. [Artifact](https://extensions.duckdb.org/v1.5.6/linux_amd64/postgres_scanner.duckdb_extension.gz) |
| `httpfs` | Downloaded gzip `19e6906934a845487c96f9c94beee250c71e32bb9be260eb27ad96939a1df5f0`, footer build `4bc690d`. [Artifact](https://extensions.duckdb.org/v1.5.6/linux_amd64/httpfs.duckdb_extension.gz) |
| Stock PostgreSQL 16.16-bookworm | Registry index in the compatibility matrix and Linux amd64 member `sha256:d755a91aff87574a57060f86ecc0d55f83ccb51ceec6ec6f904c1210d018d998`. [Registry tag](https://hub.docker.com/v2/repositories/library/postgres/tags/16.16-bookworm/) |
| SeaweedFS 4.55 Community | Registry index in the compatibility matrix and Linux amd64 member `sha256:340bc0cbb1eb0da6472bd45a7225dd9a48bae6d72771c98ead52200b5abd4352`. [Registry tag](https://hub.docker.com/v2/repositories/chrislusf/seaweedfs/tags/4.55/) |

The extension gzip footers identify `v1.5.6` and `linux_amd64`. Artifact inspection established availability and provenance. Ticket 3.1 verified both clients, all three signed extension builds, rejection controls, and independent role-scoped reads from a format 1.0 catalog on stock PostgreSQL 16.16 with local Parquet. Ticket 3.4 wires those pins into a persistent PostgreSQL and SeaweedFS deployment. The [standalone catalog interface](standalone-catalog.md) defines the identity, roles, guarded client and replacement lifecycle for Phase 3. [EXP-025](experiments/EXP-025-standalone-ducklake-artifacts.md) Stage hash-verified media offline and stop on identity, signature, permission or version mismatch.

## Catalog and storage proof

Bootstrap a stock PostgreSQL database with a dedicated metadata schema, short-lived bootstrap role, scoped writer, and independent read-only role, using an isolated network and persistent volume. Record catalog identity (server/system and database identity, metadata schema, format and data root), owner/grants, extension identities, and clean restart. Verify the DuckDB extension's documented `ducklake:postgres:` attachment with a specified S3 `DATA_PATH`, verified secret configuration, and migration disabled on the independent attachment. Keep credentials in untracked local secret inputs. Determine actual grants for the pinned build experimentally. [Connecting](https://ducklake.select/docs/stable/duckdb/usage/connecting)

Ticket 3.2 verified the SeaweedFS 4.55 service boundary with direct signed path-style upload, range, list, multipart completion and abort, scoped denials, and preserved-volume replacement. Use the verified endpoint and policy contract for the integration. AWS S3 requires separate approval and verification. [Endpoint and policy contract](seaweedfs-storage.md) · [EXP-026](experiments/EXP-026-seaweedfs-object-operations.md) · [DuckDB 1.5 S3 API requirements](https://duckdb.org/docs/1.5/core_extensions/httpfs/s3api)

Write with DuckLake SQL. Show a snapshot with actual referenced data objects through disabled inlining for the file-backed fixture or a verified flush. Capture resolved metadata paths, object size and bounded hash/range evidence, a known non-inlined payload, and an exact query from a cold separate process. Denied object credentials must prevent that file-backed read even with catalog access, and denied catalog access must prevent attach even with object access. Include retained explicit versions. An inline-only success is a control. [Data inlining](https://ducklake.select/docs/stable/duckdb/advanced_features/data_inlining) · [Time travel](https://ducklake.select/docs/stable/duckdb/usage/time_travel)

## Mutations, maintenance and recovery

Keep Bronze append-only. Separate controlled tables test update/delete, concurrent sessions, commits spanning tables, rollback and conflict handling. Independent readers verify one version at a time, including old reads held across a commit. Snapshots fix lake visibility. The [Bronze contract](bronze-ingestion-contract.md) establishes fixture completeness independently.

Use a separate disposable catalog/prefix for destructive maintenance. Compare inline and flushed states, bounded small-file growth and compaction, and exact historical reads before expiration. Dry-run and review cleanup inventories where supported. Expire only designated versions after readers/writers quiesce, prove an expired read is rejected, then verify reachable files survive cleanup and an intentional unreferenced object is handled within the guarded prefix. Record counts, bytes, metadata growth, runtime, peak resource use and retained snapshot IDs. [Maintenance guidance](https://ducklake.select/docs/stable/duckdb/maintenance/recommended_maintenance) · [Cleanup](https://ducklake.select/docs/stable/duckdb/maintenance/cleanup_of_files)

Exercise catalog restart, temporary storage denial/unavailability and process loss during a write. Observe exact pre-commit or full committed states and check for leaked objects. Rehearse matching catalog and object restoration from a quiesced disposable checkpoint, including a mismatched-restore control that fails the validation. Capture elapsed time, bounded retries and successful independent reads after recovery. Preserve the historical DuckPipe pins and files separately.

## Historical Phase 2 artifact research

### Pin the writer and reader separately

[EXP-021](experiments/EXP-021-phase-2-closeout-review.md#actual-observations) records the archived DuckPipe image and the DuckDB 1.5.1/format 0.4 reader artifacts.

### Prove the actual writer path early

The earlier colocated DuckPipe S3 probe was a proposal. See [the approach at the historical revision](https://github.com/TiaanViviers/cdc-lakehouse-lab/blob/2bfea7acf32c3e31d010f9fba42e97a12e5e7b31/docs/phase-3-storage-strategy.md#prove-the-actual-writer-path-early).
