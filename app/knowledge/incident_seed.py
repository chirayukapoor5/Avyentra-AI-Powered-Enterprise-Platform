"""Seed the fictional Checkout incident corpus for a local evidence pilot."""

import argparse
from pathlib import Path
import json
import os
from tempfile import NamedTemporaryFile

from .ingest import chunk, extract
from .store import Principal, Store

CORPUS = Path(__file__).resolve().parents[2] / "examples" / "incident-corpus"


def seed(store, tenant, corpus):
    admin = Principal(tenant, "corpus-operator", "admin")
    ids = {}
    for entry in corpus:
        filename = entry["filename"]
        content = entry["text"].encode()
        record = store.save_document(
            admin, filename, content, entry["category"], entry.get("scope", "all"),
            chunk(extract(filename, content)), 105, 18,
            effective_date=entry.get("effective_date"), expires_on=entry.get("expires_on"),
        )
        ids[filename] = record
    return ids


def demo_corpus():
    result = []
    for path in sorted(CORPUS.glob("*.md")):
        result.append({"filename": path.name, "category": path.stem, "text": path.read_text(encoding="utf-8"),
                       "effective_date": "2025-04-03"})
    return result


def provision_reader(store, tenant, key_file, *, rotate=False):
    principal = Principal(tenant, "incident-evidence-reader", "reader")
    key_file.parent.mkdir(parents=True, exist_ok=True)
    lock = key_file.with_name(key_file.name + ".lock")
    with lock.open("xb"):
        pass
    try:
        previous = key_file.read_text(encoding="utf-8").strip() if key_file.exists() else ""
        if previous and not rotate:
            return
        token = store.issue(principal, 24)
        temporary = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=key_file.parent, delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(token)
            os.replace(temporary, key_file)
        except OSError:
            store.revoke_token(principal, token)
            raise
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        if previous:
            store.revoke_token(principal, previous)
    finally:
        lock.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", default=os.environ.get("AVYENTRA_DB", ".workspace/knowledge.db"))
    parser.add_argument("--tenant", default="local-evidence")
    parser.add_argument("--key-file", type=Path)
    parser.add_argument("--corpus-json", type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--withhold-ownership", action="store_true")
    modes.add_argument("--rotate-reader", action="store_true", help="Replace the reader credential without reseeding")
    args = parser.parse_args()
    store = Store(args.database)
    if args.withhold_ownership:
        admin = Principal(args.tenant, "corpus-operator", "admin")
        for row in store.list_documents(admin):
            if row["category"] == "checkout-ownership" and row["scope"] != "admin":
                source = store.source(admin, row["id"])
                store.save_document(
                    admin, source["filename"], source["raw"], source["category"], "admin",
                    chunk(extract(source["filename"], source["raw"]), source["size"], source["overlap"]),
                    source["size"], source["overlap"], document=row["id"], expected=row["version"],
                )
        print("Checkout ownership is now restricted.")
        return
    if not args.key_file:
        parser.error("--key-file is required to provision the incident reader")
    if args.rotate_reader:
        provision_reader(store, args.tenant, args.key_file, rotate=True)
        print("Checkout reader credential replaced.")
        return
    corpus = json.loads(args.corpus_json.read_text(encoding="utf-8")) if args.corpus_json else demo_corpus()
    records = seed(store, args.tenant, corpus)
    provision_reader(store, args.tenant, args.key_file)
    print(json.dumps(records))


if __name__ == "__main__":
    main()
