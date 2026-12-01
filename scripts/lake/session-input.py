"""Pass only the current role's credentials over stdin to the client."""
import json
from pathlib import Path
import sys

root, role, mode, control = sys.argv[1:]
state = Path(root)
config = json.loads((state / "runtime.json").read_text())
principals = {entry["name"]: entry["credentials"][0] for entry in config["identities"]}
payload = {
    "role": role,
    "password": (state / role).read_text().strip(),
    "s3": principals["lake-" + role],
    "catalog_id": (state / "catalog-id").read_text().strip(),
    "data_root": "s3://lab-ducklake/",
}
if mode in {"s3-init", "s3-retired"}:
    bootstrap = json.loads((state / "bootstrap.json").read_text())
    payload["bootstrap"] = next(entry["credentials"][0] for entry in bootstrap["identities"]
                                if entry["name"] == "lake-bootstrap")
if mode == "cli":
    payload["sql"] = sys.stdin.read(65537)
    if len(payload["sql"]) > 65536:
        sys.exit("SQL input exceeds 64 KiB character limit")
if control == "password":
    payload["password"] = "invalid-password-control"
elif control == "s3":
    payload["s3"]["secretKey"] = "invalid-signature-control"
elif control == "id":
    payload["catalog_id"] = "00000000-0000-0000-0000-000000000000"
elif control == "root":
    payload["data_root"] = "s3://lab-s3-denial/"
json.dump(payload, sys.stdout)
