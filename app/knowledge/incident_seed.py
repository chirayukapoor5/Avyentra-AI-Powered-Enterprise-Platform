"""Seed the fictional Checkout incident corpus for a local evidence pilot."""

import argparse
from pathlib import Path
import json
import os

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", default=os.environ.get("AVYENTRA_DB", ".workspace/knowledge.db"))
    parser.add_argument("--tenant", default="local-evidence")
    parser.add_argument("--key-file", type=Path)
    parser.add_argument("--corpus-json", type=Path)
    parser.add_argument("--withhold-ownership", action="store_true")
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
        parser.error("--key-file is required when seeding an incident workspace")
    corpus = json.loads(args.corpus_json.read_text(encoding="utf-8")) if args.corpus_json else demo_corpus()
    records = seed(store, args.tenant, corpus)
    if not args.key_file.exists():
        args.key_file.parent.mkdir(parents=True, exist_ok=True)
        with os.fdopen(os.open(args.key_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as key:
            key.write(store.issue(Principal(args.tenant, "incident-evidence-reader", "reader"), 24))
    print(json.dumps(records))


if __name__ == "__main__":
    main()
