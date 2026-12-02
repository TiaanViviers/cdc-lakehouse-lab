"""Derive the approved amd64 worker profile from Docker Engine 29.1.3."""

import hashlib
import json
from pathlib import Path
import sys

# moby/moby docker-v29.1.3 (fbf3ed25f893), vendored moby/profiles seccomp default.
BASE_SHA256 = "01536f1d1df938ae611eba20d6349e0de7a99b6ecdee1549427a0b01b8301e28"


def main():
    baseline, output = map(Path, sys.argv[1:])
    with baseline.open("rb") as source:
        blob = source.read(65537)
    if len(blob) > 65536:
        raise SystemExit("STOP: Docker baseline seccomp profile exceeds 64 KiB")
    if hashlib.sha256(blob).hexdigest() != BASE_SHA256:
        raise SystemExit("STOP: Docker 29.1.3 baseline seccomp checksum mismatch")
    profile = json.loads(blob)
    profile["syscalls"].append({
        "names": ["unshare"],
        "action": "SCMP_ACT_ALLOW",
        "args": [{"index": 0, "op": "SCMP_CMP_EQ", "value": 0x30000000}],
    })
    with output.open("x") as destination:
        json.dump(profile, destination, indent=2)
        destination.write("\n")


if __name__ == "__main__":
    main()
