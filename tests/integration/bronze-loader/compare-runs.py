"""Compare the full run and a fresh legacy replay in the captured guest console."""
import argparse
import json
from pathlib import Path


def compare(console):
    evidence = {}
    for line in console.splitlines():
        if not line.startswith(("Batch {", "Cut {")):
            continue
        kind, data = line.split(" ", 1)
        record = json.loads(data)
        if record["generation_id"] != "v1-seed42-legacy":
            continue
        catalog = record.pop("catalog_id")
        snapshot = record.pop("snapshot_id")
        evidence.setdefault(catalog, []).append((kind, snapshot, record))

    if len(evidence) != 2:
        raise ValueError(f"expected two fresh catalog identities, found {len(evidence)}")
    logical_runs = []
    for catalog, records in evidence.items():
        batches = [(snapshot, entry["batch_id"]) for kind, snapshot, entry in records if kind == "Batch"]
        cuts = [(snapshot, entry["batch_id"]) for kind, snapshot, entry in records
                if kind == "Cut" and entry["mode"] == "retained"]
        current = [(snapshot, entry["batch_id"]) for kind, snapshot, entry in records
                   if kind == "Cut" and entry["mode"] == "current"]
        if len(cuts) != 10 or batches != cuts or current != cuts[-1:]:
            raise ValueError(f"{catalog}: receipts and retained/current cuts differ")
        snapshot_ids = [snapshot for snapshot, _ in cuts]
        if snapshot_ids != sorted(set(snapshot_ids)):
            raise ValueError(f"{catalog}: expected ten ascending committed snapshots")
        logical_runs.append([(kind, entry) for kind, _, entry in records])
        print(f"{catalog} retained snapshots {snapshot_ids}")
    if logical_runs[0] != logical_runs[1]:
        raise ValueError("replay changed legacy lineage, exact delivery digests or certified cuts")
    print("Fresh catalog replay matched all 10 legacy batch receipts and 11 legacy cuts")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("console", type=Path)
    args = parser.parse_args()
    compare(args.console.read_text(encoding="utf-8", errors="replace"))
