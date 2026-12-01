"""Verify the registry tag and linux/amd64 member before staging offline."""
import hashlib
import json
from urllib.request import Request, urlopen

PINS = (
    ("library/postgres", "16.16-bookworm",
     "cd0e9518bda5f2ea667ff84d22795d089720c883f288e215d97ce57437e8ef37",
     "d755a91aff87574a57060f86ecc0d55f83ccb51ceec6ec6f904c1210d018d998"),
    ("chrislusf/seaweedfs", "4.55",
     "7ca46aeae2f223b37e5d91593c17ab37738eec6df6ab69b48a0487f7643342b9",
     "340bc0cbb1eb0da6472bd45a7225dd9a48bae6d72771c98ead52200b5abd4352"),
)
MEDIA_TYPES = (
    "application/vnd.oci.image.index.v1+json,application/vnd.oci.image.manifest.v1+json,"
    "application/vnd.docker.distribution.manifest.list.v2+json,"
    "application/vnd.docker.distribution.manifest.v2+json"
)


def verify(repo, tag, index, member):
    auth = f"https://auth.docker.io/token?service=registry.docker.io&scope=repository:{repo}:pull"
    with urlopen(auth, timeout=15) as response:
        token = json.load(response)["token"]

    def fetch(reference, expected):
        req = Request(f"https://registry-1.docker.io/v2/{repo}/manifests/{reference}",
                      headers={"Authorization": f"Bearer {token}", "Accept": MEDIA_TYPES})
        with urlopen(req, timeout=15) as response:
            data = response.read(1_048_577)
            if len(data) > 1_048_576 or hashlib.sha256(data).hexdigest() != expected:
                raise SystemExit(f"STOP: {repo} manifest digest mismatch at {reference}")
        return json.loads(data)

    manifest_index = fetch(tag, index)
    matches = [entry["digest"] for entry in manifest_index["manifests"]
               if entry.get("platform") == {"os": "linux", "architecture": "amd64"}]
    if matches != [f"sha256:{member}"]:
        raise SystemExit(f"STOP: {repo} linux/amd64 mismatch: {matches}")
    config = fetch(matches[0], member)["config"]["digest"]
    print(f"{repo}:{tag} index=sha256:{index} linux/amd64={matches[0]} config={config}")


if __name__ == "__main__":
    for pin in PINS:
        verify(*pin)
