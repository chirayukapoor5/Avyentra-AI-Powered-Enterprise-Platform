import argparse
import json
import os
from pathlib import Path
import re

from app.knowledge.ingest import chunk, extract
from app.knowledge.store import Principal, ROLES, Store


def name(value: str) -> str:
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,62}", value):
        raise argparse.ArgumentTypeError("Use lowercase letters, digits, dots, underscores or dashes.")
    return value


def main():
    parser = argparse.ArgumentParser(description="Provision a local Avyentra workspace.")
    parser.add_argument("--db", default=os.getenv("AVYENTRA_DB", ".workspace/knowledge.db"))
    commands = parser.add_subparsers(dest="command", required=True)
    issue = commands.add_parser("issue")
    issue.add_argument("tenant", type=name)
    issue.add_argument("user", type=name)
    issue.add_argument("role", choices=ROLES)
    issue.add_argument("--hours", type=int, default=8, choices=range(1, 721), metavar="1–720")
    revoke = commands.add_parser("revoke")
    revoke.add_argument("tenant", type=name)
    revoke.add_argument("user", type=name)
    backup = commands.add_parser("backup")
    backup.add_argument("destination", type=Path)
    prune = commands.add_parser("prune")
    prune.add_argument("tenant", type=name)
    prune.add_argument("--days", type=int, required=True)
    demo = commands.add_parser("demo")
    demo.add_argument("--tenant", type=name, default="factory-demo")
    args = parser.parse_args()
    if args.command in {"backup", "prune"} and not Path(args.db).is_file():
        parser.error("The source workspace database does not exist.")
    store = Store(args.db)
    if args.command == "issue":
        print(store.issue(Principal(args.tenant, args.user, args.role), args.hours))
    elif args.command == "revoke":
        print(f"Revoked {store.revoke(args.tenant, args.user)} token(s).")
    elif args.command == "backup":
        store.backup(args.destination)
        print(f"Snapshot verified at {args.destination}.")
    elif args.command == "prune":
        print(json.dumps(store.prune(args.tenant, args.days)))
    else:
        folder = Path(__file__).resolve().parents[2] / "evaluation" / "corpus"
        admin = Principal(args.tenant, "demo-admin", "admin")
        for document in sorted(folder.glob("*.md")):
            if document.name.startswith(("restricted-", "other-tenant-")):
                continue
            raw = document.read_bytes()
            store.save_document(admin, document.name, raw, "demo", "all", chunk(extract(document.name, raw)), 105, 18)
        print(f"Loaded synthetic documents for {args.tenant}.")
        print(f"Admin token: {store.issue(admin, 8)}")
        print(f"Reader token: {store.issue(Principal(args.tenant, 'demo-reader', 'reader'), 8)}")


if __name__ == "__main__":
    main()
