# EXP-026 — Authenticated SeaweedFS object operations

- **Date:** 2026-12-01 UTC
- **Research question IDs:** R07, R15
- **Status:** Passed for the scoped direct S3 API trial
- **Ticket:** [3.2 / #67](https://github.com/TiaanViviers/cdc-lakehouse-lab/issues/67)
- **Operator:** repository coding agent
- **Branch/base:** `feature/3.2-seaweedfs-operations` from `003d935` on `origin/main`
- **Software:** SeaweedFS Community 4.55 build `a98c9e271`, Linux amd64. Guest Ubuntu 24.04.5 LTS, Linux 6.8.0-147-generic, Docker Engine 29.1.3 with containerd, Compose 2.40.3, guest CPython 3.12.3, probe CPython 3.12.12.

## Hypothesis

Two scoped principals can perform their respective operations on the local path-style S3 endpoint. The same volume preserves completed object bytes and bucket state across clean container replacement. Invalid signatures, anonymous access and unauthorized bucket or operation combinations return explicit S3 denials.

## Preconditions

Stage both reviewed OCI indexes with their Linux amd64 content. Keep the images, credentials and disposable guest overlay outside Git.

| Image | OCI index SHA-256 | Linux amd64 manifest SHA-256 | Config SHA-256 |
| --- | --- | --- | --- |
| SeaweedFS 4.55 | `7ca46aeae2f223b37e5d91593c17ab37738eec6df6ab69b48a0487f7643342b9` | `340bc0cbb1eb0da6472bd45a7225dd9a48bae6d72771c98ead52200b5abd4352` | `2645139b94f93a221f28d7d29704a365c2e836b5f06fc910bbe17752be21576b` |
| Python 3.12.12-slim-bookworm | `593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c` | `2986c55feb36e6cae00fa1fefb454283e4b33f35e75ff8bdd123b134130be301` | `9cb180cb36bd45dc786105b834d3cb5f3b1d69a6a63c79ca10fc64f108aa649a` |

[SeaweedFS registry tag](https://hub.docker.com/v2/repositories/chrislusf/seaweedfs/tags/4.55/) · [Python registry tag](https://hub.docker.com/v2/repositories/library/python/tags/3.12.12-slim-bookworm/)

**Verified documentation, 2026-12-01.** Tagged SeaweedFS source defines the `server` flags, a shared bind address for S3 HTTP and S3 gRPC, and static `Action:bucket` authorization. SigV4 signs canonical requests. S3 multipart permits a 5 MiB first part and a smaller final part. Docker's iptables backend dispatches routed traffic through `DOCKER-USER`. The guest needs bridge netfilter to apply the companion gRPC rule between peers on the same bridge. [Server flags](https://github.com/seaweedfs/seaweedfs/blob/4.55/weed/command/server.go) · [S3 listeners](https://github.com/seaweedfs/seaweedfs/blob/4.55/weed/command/s3.go) · [Authorization](https://github.com/seaweedfs/seaweedfs/blob/4.55/weed/s3api/auth_credentials.go) · [SigV4](https://docs.aws.amazon.com/AmazonS3/latest/API/sig-v4-header-based-auth.html) · [Multipart limits](https://docs.aws.amazon.com/AmazonS3/latest/userguide/qfacts.html) · [Docker firewall rules](https://docs.docker.com/engine/network/firewall-iptables/)

**Decision.** Use one SeaweedFS process as UID 1000, with a LevelDB2 filer and one named volume. Expose S3 HTTP on an internal bridge. Restrict master, filer and volume services to loopback and drop peer access to the companion gRPC port in both firewall families. Disable embedded IAM, automatic bucket creation, Iceberg, Lance and master telemetry. Retire bootstrap at replacement by mounting the runtime-only identity file. [Endpoint and policy contract](../seaweedfs-storage.md)

## Procedure

1. Stage and checksum the read-only media and run the [disconnected guest procedure](../seaweedfs-storage.md#reproduce-the-disposable-trial) under the exclusive runtime lock through poweroff.
2. Probe the actual bridge for IPv4/IPv6 host and cross-bridge isolation. Check private listener reachability from a peer, create the scoped buckets, and seed a known sibling object.
3. Put 4,096 deterministic bytes and complete a two-part upload. Compare PUT and part ETags to local MD5 values, readbacks to exact bytes, and the exact range at offsets 250–279. Send one part to a separate upload and abort it. Check the abandoned key, upload ID and active uploads.
4. Probe bad credentials, anonymous access, reader mutations, bootstrap scope and sibling access by both lake identities. Re-read controls after the denials.
5. Stop and replace the service with the same named volume and the runtime-only identity file. Repeat the isolation, exact bytes, range, listing, aborted-state and authorization checks. Stop and tear down the project.
6. Run `make help check BASE=origin/main`, `make test-unit`, `sh tests/repository-checks.sh` and `bash -n tests/integration/seaweedfs/run.sh`.

## Expected results

The sibling control is available to bootstrap and denied to ordinary lake principals. The readbacks match the fixture before and after replacement. Failed mutations leave exact data intact. The aborted key and upload ID are absent. The retired bootstrap credential is rejected. Both containers stay within the configured envelope and teardown removes the disposable resources.

## Actual observations

Two preliminary boots stopped before object-store startup because the harness compared Docker's index-level inspection to the platform digest. Platform inspection and the running container's manifest descriptor then agreed with the reviewed member. The next boot showed that `br_netfilter` was absent. It removed the partially provisioned bridge and rules. Loading the module in the disposable guest established the required IPv4 and IPv6 bridge hooks. Two complete runs on fresh overlays passed all S3 assertions. The second run also asserted the probe cgroup limits and checked that the guest returned to its initial Docker network inventory.

| Check | Observed |
| --- | --- |
| Authenticated bootstrap | Both approved buckets returned HTTP 200. A third bucket returned 403 `AccessDenied`. The seeded sibling control read back with exact bytes. |
| Small object and range | PUT and GET returned 200. The 4,096-byte SHA-256 was `c8f5d0341d54d951a71b136e6e2afcb14d11ed8489a7ae126a8fee0df6ecf193`. The HTTP 206 response carried `Content-Range: bytes 250-279/4096` and the exact 30 requested bytes. |
| Multipart complete | Two parts of 5,242,880 and 1,024 bytes matched their MD5 ETags. Completion returned HTTP 200 with a success document. The 5,243,904-byte object matched by byte comparison and SHA-256 `a7ab20d670aebd2a1e3fe6e7e4561fe784e9d94e7c547b29c58e9a6bd3f5bfe2`. |
| Multipart abort | HTTP 204 after one part had been stored. GET returned 404 `NoSuchKey`, ListParts returned 404 `NoSuchUpload`, and the active upload listing was empty. |
| Denials | Signature mismatch returned 403 `SignatureDoesNotMatch`. Unknown and retired bootstrap keys returned 403 `InvalidAccessKeyId`. Anonymous read/write, reader overwrite/delete, and both lake principals' sibling read/list/write returned 403 `AccessDenied`. The original lake and sibling contents still matched. |
| Persistence | The new container ID mounted the same named volume. Exact bytes, range, hashes and the complete two-key listing matched before and after replacement. The aborted key and active multipart listing remained empty. |
| Service boundary | No published ports. Positive peer/host/cross-bridge controls worked from their intended locations. The workload bridge denied host IPv4/IPv6, LAN/VPN test paths and delegated DNS. Peer connections to private ports were refused except TCP 18333, which timed out in both families while its listener was present. Both firewall counters recorded dropped packets. |
| Shutdown | Both containers exited cleanly without OOM. The harness removed containers, the disposable volume, bridge, firewall rules and credentials. QEMU powered down before releasing the lock. |

The store used 0.75 CPU, 512 MiB, zero swap, 96 PIDs and 256 open files. Go was configured with one scheduler thread and a 384 MiB soft memory target. S3 had one in-flight upload, an 8 MiB in-flight upload budget, a five-second limit wait, 16 MiB of reader buffers and a 10-second idle connection timeout. The store allowed four volumes, with a 32 MiB allocation threshold and a one-volume growth batch. The run stops at 96 MiB allocated disk or 1 GiB minimum free space. Those are sampled experiment bounds. Docker used two 2 MiB rotating store logs. The sequential probe used one HTTP connection at a time, a 12-second socket timeout, zero API retries, a 35-second Docker command deadline, a 96 MiB memory cap a 0.5 CPU cap, zero swap, 32 PIDs and 64 open files. Across the two runs, the highest observed store memory peak was 257,544,192 bytes, maximum PIDs was 20, and maximum volume allocation was 10,516 KiB. OOM counters stayed at zero.

**Offline checks.** All 50 unit tests and all five repository regression controls passed. Repository checks against `origin/main`, Bash syntax, Python compilation and the evidence checksum passed.

## Evidence artifacts

The [guest harness](../../tests/integration/seaweedfs/run.sh), [S3 probe](../../tests/integration/seaweedfs/probe.py) and [Compose profile](../../compose.storage.yaml) encode the procedure and assertions. [Redacted guest transcript excerpts](evidence/EXP-026-guest-observations.txt) record the two successful runs, including ISO media checks, API results, effective cgroup and disk measurements, and poweroffs. [Evidence checksum](evidence/EXP-026.sha256)

## Interpretation

The observed result verifies the direct S3 API slice of R07. R15 gains an isolated object-service boundary. The full research questions remain open for actual DuckLake file references, Parquet reads, combined catalog/object access, and worker compute.

## Limitations and follow-up

Tickets 3.4–3.5 verify the pinned DuckDB/httpfs and DuckLake clients. The experiment covers one bounded workload in an isolated guest with a clean same-volume container replacement. Claims about TLS, concurrent or large workloads, abrupt host loss, versioning, cryptographic object integrity under transport changes and compatibility with AWS require separate evidence.
