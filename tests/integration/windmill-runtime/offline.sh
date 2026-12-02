#!/usr/bin/env bash
# Verify local artifacts and the Flow JSON against the tagged API. Runs no services.
set -euo pipefail
umask 077
media=$(realpath "${1:?staging directory required}")
schema=$(realpath "${2:?v1.883.0 openapi-deref.json required}")
scratch=$(realpath -m "${3:?new scratch directory required}")
suite=$(dirname "$(realpath "$0")")
mkdir "$scratch"
(cd "$media" && sha256sum -c "$suite/../ducklake-artifacts/SHA256SUMS")
layer=f696e76357ac3765188e4996c2376cd7c560a7ea6f2f728654b19f0c8ea8a0fb
runtime=tmp/windmill/cache/py_runtime/cpython-3.12.16-linux-x86_64-gnu
tar -xOf "$media/windmill.tar" "blobs/sha256/$layer" > "$scratch/python.tar.gz"
printf '%s  %s\n' "$layer" "$scratch/python.tar.gz" | sha256sum -c
tar --no-same-owner --no-same-permissions -xzf "$scratch/python.tar.gz" -C "$scratch" "$runtime"
python="$scratch/$runtime/bin/python3.12"
printf '%s  %s\n' \
    e74c565bbccaaf3c2ec6527962890418ab6fe740c19129b02ae1b7effc322230 "$python" \
    3d31277a5aba24ba5ac641d048ce09eb267c11678b0a317287621682ae37487b "$scratch/$runtime/lib/libpython3.12.so.1.0" |
    sha256sum -c
python3 -m zipfile -e "$media"/duckdb-1.5.6-*.whl "$scratch/wheel"
for extension in ducklake postgres_scanner httpfs wrong-ducklake; do
    gzip -dc "$media/$extension.duckdb_extension.gz" > "$scratch/$extension.duckdb_extension"
done
printf '%s  %s\n' \
    ea906a0ffba2dabe96935e8ca19b5214b50640490a27db9139e86c5d369edb64 "$scratch/ducklake.duckdb_extension" \
    6706047a549bbb4b73afe6c81c87df2f6daf863545bf38b8af2fc2d60e501fc3 "$scratch/postgres_scanner.duckdb_extension" \
    ff36e7d2561e21b958c243c6bd5f6a10cfc055a98ea76c0280b94728b57588e2 "$scratch/httpfs.duckdb_extension" |
    sha256sum -c
PYTHONPATH="$scratch/wheel" "$python" "$suite/offline-wheel.py" "$scratch"
jq --rawfile script "$suite/probe.py" '.value.modules[0].value.content = $script' "$suite/flow.json" > "$scratch/flow.json"
python3 - "$schema" "$scratch/flow.json" <<'PY'
import json
import sys
from importlib.metadata import version
from pathlib import Path
from jsonschema import Draft7Validator, RefResolver

openapi, flow = [json.loads(Path(file).read_text()) for file in sys.argv[1:]]
schema = openapi["paths"]["/w/{workspace}/flows/create"]["post"]["requestBody"]["content"]["application/json"]["schema"]
Draft7Validator(schema, resolver=RefResolver.from_schema(openapi)).validate(flow)
print("Flow payload validated against v1.883.0 OpenAPI with jsonschema", version("jsonschema"))
PY
