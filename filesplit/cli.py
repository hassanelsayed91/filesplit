"""Command line interface for FileSplit."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import core

BANNER = "FileSplit {v} - split big files, merge them back verified".format(v=core.VERSION)


def _utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass


def _print_split_plan(plan: core.SplitPlan, limit: int | None = None) -> None:
    stats = core.summarize(plan.parts)
    print(f"  source: {plan.source}")
    print(f"  size:   {core.human_size(plan.source_size)}   mode: {plan.mode}")
    print(f"  parts:  {len(plan.parts)}   output: {plan.out_dir}")
    if limit is not None:
        print()
        for part in plan.parts[:limit]:
            print(f"  {part.path.name}   {core.human_size(part.size)}")
        if len(plan.parts) > limit:
            print(f"  ... and {len(plan.parts) - limit} more")
    print()


def cmd_split(args: argparse.Namespace) -> int:
    mode = "size"
    if args.parts:
        mode = "parts"
    elif args.lines:
        mode = "lines"
    plan = core.plan_split(args.file, out_dir=args.out, mode=mode,
                            size=args.size, parts=args.parts, lines=args.lines)
    print(f"\n{BANNER}\n")
    _print_split_plan(plan, limit=args.limit)
    if args.dry_run:
        print("  dry run: nothing was changed.\n")
        return 0
    if not args.yes:
        if not sys.stdin.isatty():
            print("  refusing to write files without --yes in a non-interactive shell.\n")
            return 2
        answer = input(f"  Create {len(plan.parts)} part(s)? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("  cancelled.\n")
            return 0

    summary, journal = core.execute_split(plan)
    print(f"  created: {summary.get('created', 0)}   errors: {summary.get('error', 0)}")
    if plan.manifest and plan.manifest.exists():
        print(f"  manifest: {plan.manifest}")
    if journal:
        print(f"  undo with:  filesplit undo \"{journal}\"")
    print()
    return 0 if summary.get("error", 0) == 0 else 1


def cmd_merge(args: argparse.Namespace) -> int:
    parts = [Path(p) for p in args.parts]
    manifest = Path(args.manifest) if args.manifest else None
    if not parts and args.folder:
        folder = Path(args.folder)
        manifest = manifest or core.find_manifest(folder)
        parts = core.find_parts(folder)
    if not parts:
        print("error: no parts found", file=sys.stderr)
        return 1

    plan = core.plan_merge(parts, out_path=args.out, manifest=manifest)
    print(f"\n{BANNER}\n")
    print(f"  parts: {len(plan.parts)}")
    print(f"  output: {plan.out_path}")
    if plan.expected_sha256:
        print("  manifest found - the merged file will be hash verified")
    print()
    if args.dry_run:
        print("  dry run: nothing was changed.\n")
        return 0
    if not args.yes:
        if not sys.stdin.isatty():
            print("  refusing to write files without --yes in a non-interactive shell.\n")
            return 2
        answer = input(f"  Merge into {plan.out_path.name}? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("  cancelled.\n")
            return 0

    summary, journal = core.execute_merge(plan)
    print(f"  created: {summary.get('created', 0)}   errors: {summary.get('error', 0)}")
    if summary.get("verified"):
        print("  verified: the merged file matches the original hash")
    if summary.get("mismatch"):
        print(f"  WARNING: {plan.error}")
    if journal:
        print(f"  undo with:  filesplit undo \"{journal}\"")
    print()
    return 0 if summary.get("error", 0) == 0 and not summary.get("mismatch") else 1


def cmd_verify(args: argparse.Namespace) -> int:
    manifest = Path(args.manifest) if args.manifest else core.find_manifest(args.folder)
    if not manifest:
        print("error: no manifest found", file=sys.stderr)
        return 1
    ok, problems = core.verify_manifest(manifest)
    print(f"\n{BANNER}\n  manifest: {manifest}\n")
    if ok:
        print("  all parts match the manifest.\n")
        return 0
    print("  problems:")
    for problem in problems:
        print(f"    - {problem}")
    print()
    return 1


def cmd_undo(args: argparse.Namespace) -> int:
    journal = Path(args.journal).expanduser() if args.journal else None
    summary, used = core.undo(journal, dry_run=args.dry_run)
    if not used:
        print("No journal found - nothing to undo.")
        return 1
    prefix = "would remove" if args.dry_run else "removed"
    print(f"\n{BANNER}\n  journal: {used}\n")
    print(f"  {prefix}: {summary.get('removed', 0)}   "
          f"missing: {summary.get('missing', 0)}   errors: {summary.get('error', 0)}\n")
    return 0


def cmd_journals(args: argparse.Namespace) -> int:
    journals = core.list_journals()
    if not journals:
        print(f"No journals yet in {core.journal_dir()}")
        return 0
    print(f"\n  {len(journals)} journal(s) in {core.journal_dir()}\n")
    for path in journals[:args.limit]:
        import datetime as _dt
        stamp = _dt.datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
        print(f"  {stamp}   {path.name}")
    print()
    return 0


def cmd_gui(args: argparse.Namespace) -> int:
    try:
        from .gui import main as gui_main
    except ImportError as exc:
        print(f"Tkinter is not available: {exc}", file=sys.stderr)
        return 1
    gui_main(args.file)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="filesplit",
        description="Split large files into parts and merge them back with hash verification.",
    )
    parser.add_argument("--version", action="version", version=f"FileSplit {core.VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    split = sub.add_parser("split", help="split a file into parts")
    split.add_argument("file", help="file to split")
    split.add_argument("--size", help="part size, e.g. 100mb (default 100 MiB)")
    split.add_argument("--parts", type=int, help="split into this many parts")
    split.add_argument("--lines", type=int, help="split a text file into parts of N lines")
    split.add_argument("--out", help="output folder (default: next to the source)")
    split.add_argument("-y", "--yes", action="store_true", help="skip the confirmation prompt")
    split.add_argument("--dry-run", action="store_true", help="show the plan, write nothing")
    split.add_argument("-n", "--limit", type=int, default=20, help="how many parts to print")
    split.set_defaults(func=cmd_split)

    merge = sub.add_parser("merge", help="merge parts back into one file")
    merge.add_argument("parts", nargs="*", help="part files (or use --folder)")
    merge.add_argument("--folder", help="folder holding the parts and the manifest")
    merge.add_argument("--out", help="output file (default: the original name)")
    merge.add_argument("--manifest", help="manifest file to verify against")
    merge.add_argument("-y", "--yes", action="store_true", help="skip the confirmation prompt")
    merge.add_argument("--dry-run", action="store_true", help="show the plan, write nothing")
    merge.set_defaults(func=cmd_merge)

    verify = sub.add_parser("verify", help="check parts against a manifest")
    verify.add_argument("folder", nargs="?", help="folder holding the manifest")
    verify.add_argument("--manifest", help="manifest file")
    verify.set_defaults(func=cmd_verify)

    undo = sub.add_parser("undo", help="remove files a run created")
    undo.add_argument("journal", nargs="?", help="journal file (default: most recent)")
    undo.add_argument("--dry-run", action="store_true", help="show what would be removed")
    undo.set_defaults(func=cmd_undo)

    journals = sub.add_parser("journals", help="list saved journals")
    journals.add_argument("-n", "--limit", type=int, default=20)
    journals.set_defaults(func=cmd_journals)

    gui = sub.add_parser("gui", help="open the desktop app")
    gui.add_argument("file", nargs="?", help="file to open with")
    gui.set_defaults(func=cmd_gui)

    return parser


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (FileNotFoundError, NotADirectoryError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
