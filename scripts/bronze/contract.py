"""Wire format and input bounds shared by the fixture producer and reader."""

import hashlib
import json
from pathlib import Path

MANIFEST_PATH = Path(__file__).with_name("manifest.json")
MAX_DELIVERIES = 128
MAX_RECORD_BYTES = 4096
MAX_TRANSACTION_SEQ = 32
MAX_GROUP_ROWS = 32
MAX_DELIVERY_SEQ = 1024


class ContractError(ValueError):
    """The supplied Bronze view violates the fixture contract."""


def load_manifest():
    with MANIFEST_PATH.open(encoding="utf-8") as source:
        return json.load(source)


def canonical_line(record):
    return (json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                       allow_nan=False) + "\n").encode("utf-8")


def digest(records):
    checksum = hashlib.sha256()
    for record in records:
        checksum.update(canonical_line(record))
    return checksum.hexdigest()


def record_id(stream, generation, kind, *position):
    return canonical_line([stream, generation, kind, *position]).decode("utf-8").rstrip("\n")


def unique_object(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ContractError(f"duplicate JSON field {name!r}")
        result[name] = value
    return result


def read_deliveries(source):
    """Read one bounded binary JSONL view, rejecting noncanonical input."""
    for index in range(MAX_DELIVERIES + 1):
        line = source.readline(MAX_RECORD_BYTES + 1)
        if not line:
            break
        if index == MAX_DELIVERIES:
            raise ContractError("delivery count exceeds bound")
        if len(line) > MAX_RECORD_BYTES:
            raise ContractError(f"line {index + 1}: record exceeds byte bound")
        try:
            if not line.startswith(b"{"):
                raise ValueError("expected a JSON object")
            record = json.loads(line.decode("utf-8"), object_pairs_hook=unique_object)
            if canonical_line(record) != line:
                raise ValueError("expected canonical JSONL")
        except (ValueError, UnicodeError, RecursionError) as error:
            raise ContractError(f"line {index + 1}: {error}") from error
        yield record
