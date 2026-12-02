"""Stage a reviewed linux/amd64 registry image for the offline lab VM."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import shutil
import tarfile
import tempfile
from urllib.request import Request, urlopen


REPOSITORY = "docker.io/library/postgres"
REGISTRY = "https://registry-1.docker.io/v2/library/postgres"
INDEX = "sha256:cd0e9518bda5f2ea667ff84d22795d089720c883f288e215d97ce57437e8ef37"
INDEX_TYPE = "application/vnd.oci.image.index.v1+json"
MANIFEST_TYPE = "application/vnd.oci.image.manifest.v1+json"


IMAGES = {
    "seaweedfs": (
        "docker.io/chrislusf/seaweedfs",
        "sha256:7ca46aeae2f223b37e5d91593c17ab37738eec6df6ab69b48a0487f7643342b9",
        "sha256:340bc0cbb1eb0da6472bd45a7225dd9a48bae6d72771c98ead52200b5abd4352",
    ),
    "python": (
        "docker.io/library/python",
        "sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c",
        "sha256:2986c55feb36e6cae00fa1fefb454283e4b33f35e75ff8bdd123b134130be301",
    ),
    "windmill": (
        "ghcr.io/windmill-labs/windmill",
        "sha256:f7eda36e78ba3df7ff566ff0a02b9af90d46311fca674b33d20de062efeacd89",
        "sha256:2034afd2004f01c81ba4cc7457c3524d7fef23469bb49077a6be432ea88b6ac3",
    ),
    "windmill-state": (
        "docker.io/library/postgres",
        "sha256:eece53c7c4410fb9c6556a19b8e0f2d61708a5893e2aa0a1e3c716661374ab18",
        "sha256:32f5fdbf4d27ebe0d4552313126a593400f40b21bff207e43617b2305838bce3",
    ),
}


def stage(output, image="source"):
    repository, index_digest, expected_manifest = (
        (REPOSITORY, INDEX, None) if image == "source" else IMAGES[image]
    )
    host, path = repository.split("/", 1)
    if host == "ghcr.io":
        registry = f"https://ghcr.io/v2/{path}"
        token_url = f"https://ghcr.io/token?scope=repository:{path}:pull"
    else:
        registry = REGISTRY if image == "source" else f"https://registry-1.docker.io/v2/{path}"
        token_url = f"https://auth.docker.io/token?service=registry.docker.io&scope=repository:{path}:pull"
    with urlopen(token_url, timeout=30) as response:
        token = json.load(response)["token"]

    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        layout = Path(directory)
        blobs = layout / "blobs" / "sha256"
        blobs.mkdir(parents=True)

        def fetch(kind, digest):
            match = re.fullmatch(r"sha256:([0-9a-f]{64})", digest)
            if not match:
                raise ValueError(f"Invalid SHA-256 digest: {digest}")
            hex_digest = match[1]
            path = blobs / hex_digest
            request = Request(f"{registry}/{kind}/{digest}", headers={
                "Accept": f"{INDEX_TYPE},{MANIFEST_TYPE}",
            })
            request.add_unredirected_header("Authorization", f"Bearer {token}")
            with urlopen(request, timeout=30) as response, path.open("xb") as file:
                shutil.copyfileobj(response, file)
            with path.open("rb") as file:
                if hashlib.file_digest(file, "sha256").hexdigest() != hex_digest:
                    raise ValueError(f"Registry content failed verification: {digest}")
            return path

        index = fetch("manifests", index_digest)
        platform = {"os": "linux", "architecture": "amd64"}
        descriptors = json.loads(index.read_bytes())["manifests"]
        descriptor = next((item for item in descriptors if item.get("platform") == platform), None)
        if descriptor is None:
            raise ValueError("Registry index has no linux/amd64 manifest")
        if expected_manifest and descriptor["digest"] != expected_manifest:
            raise ValueError("Registry index does not match the reviewed amd64 manifest")
        manifest = json.loads(fetch("manifests", descriptor["digest"]).read_bytes())
        digests = {item["digest"] for item in [manifest["config"], *manifest["layers"]]}
        with ThreadPoolExecutor(max_workers=5) as pool:
            list(pool.map(lambda digest: fetch("blobs", digest), digests))

        # Preserve the registry index byte for byte. Docker's containerd store
        # loads the archive with only the blobs needed by the guest platform.
        ref = f"{repository}@{index_digest}"
        (layout / "index.json").write_text(json.dumps({"schemaVersion": 2, "manifests": [{
            "mediaType": INDEX_TYPE, "size": index.stat().st_size, "digest": index_digest,
            "annotations": {"io.containerd.image.name": ref, "org.opencontainers.image.ref.name": ref},
        }]}), encoding="utf-8")
        (layout / "oci-layout").write_text('{"imageLayoutVersion":"1.0.0"}', encoding="utf-8")
        with tarfile.open(output, "x") as archive:
            for entry in ("index.json", "oci-layout", "blobs"):
                archive.add(layout / entry, arcname=entry)

    print(f"linux/amd64 index={index_digest} manifest={descriptor['digest']} config={manifest['config']['digest']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new OCI archive outside version control")
    parser.add_argument("--image", choices=("source", *IMAGES), default="source")
    args = parser.parse_args()
    stage(args.output, args.image)
