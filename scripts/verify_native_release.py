"""Check the exact three native image inputs against the reviewed release receipt."""
import argparse
import hashlib
import json
from pathlib import Path


def check(directory, receipt):
    records = json.loads(receipt.read_text(encoding="utf-8"))["releaseFiles"]
    required = {"coverage.json", "verified.csv", "search.sqlite"}
    if set(records) != required:
        raise ValueError("The reviewed receipt must describe all three native release inputs.")
    for name in sorted(required):
        path = directory / name
        record = records[name]
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if path.stat().st_size != record["bytes"] or digest != record["sha256"]:
            raise ValueError(f"{name} does not match the reviewed release receipt.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--receipt", type=Path, default=Path("examples/corpus_release/receipt.json"))
    args = cli.parse_args()
    check(args.directory, args.receipt)
    print("All three native release inputs match the reviewed receipt.")
