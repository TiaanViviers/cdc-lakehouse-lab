"""Generate disposable static SeaweedFS principals in a private directory."""

import json
import os
from pathlib import Path
import secrets
import sys

LAKE = "lab-ducklake"
SIBLING = "lab-s3-denial"


def generate(directory):
    def identity(name, actions):
        return {"name": name, "actions": actions, "credentials": [{
            "accessKey": secrets.token_hex(12),
            "secretKey": secrets.token_hex(32),
        }]}

    reader = identity("lake-reader", [f"Read:{LAKE}", f"List:{LAKE}"])
    writer = identity("lake-writer", [f"Read:{LAKE}", f"List:{LAKE}", f"Write:{LAKE}"])
    bootstrap = identity("lake-bootstrap", [f"Admin:{LAKE}", f"Admin:{SIBLING}"])
    directory.mkdir(mode=0o700)
    for filename, identities in (("bootstrap.json", [reader, writer, bootstrap]),
                                 ("runtime.json", [reader, writer])):
        path = directory / filename
        with open(path, "x", opener=lambda p, flags: os.open(p, flags, 0o600)) as out:
            json.dump({"identities": identities}, out)


if __name__ == "__main__":
    if sys.argv[1] == "redact":
        config = json.loads(Path(sys.argv[2]).read_text())
        text = sys.stdin.read()
        for identity in config["identities"]:
            for credential in identity["credentials"]:
                for value in credential.values():
                    text = text.replace(value, "<redacted>")
        sys.stdout.write(text)
    else:
        generate(Path(sys.argv[1]))
