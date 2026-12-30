"""`orberad triage SUBCOMMAND`: all of it only reads."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, TextIO

from orberad_triage import digest, render, reports, rules, runtime, status, worktrees
from orberad_triage.safetext import clean, scrub


class Command:
    @staticmethod
    def configure(parser: argparse.ArgumentParser) -> None:
        sub = parser.add_subparsers(dest="action", required=True, metavar="ACTION")
        common = argparse.ArgumentParser(add_help=False)
        common.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

        def add(name: str, text: str) -> argparse.ArgumentParser:
            return sub.add_parser(name, help=text, parents=[common])

        add("flags", "agents flagged by your rules")
        found = add("rules", "the rules in force")
        found.add_argument(
            "--example", action="store_true", help="print a rules file to start from"
        )
        add("conflicts", "agents that share a checkout or a branch")
        trees = add("worktrees", "linked git worktrees").add_mutually_exclusive_group()
        trees.add_argument("--host", help="another machine")
        trees.add_argument("--all", action="store_true", help="every machine")
        add("status", "the fleet by project").add_argument("target", nargs="*", metavar="TARGET")
        add("digest", "what agents did").add_argument("--since", default="12h")

    @staticmethod
    def run(args: argparse.Namespace, out: TextIO) -> int:
        as_json = bool(getattr(args, "json", False))
        if args.action == "rules" and args.example:
            out.write(rules.STARTER)
            return 0

        def show(data: dict[str, Any], text: str) -> None:
            if as_json:
                line = json.dumps(scrub(data), separators=(",", ":"), ensure_ascii=False)
                print(line, file=out)
            else:
                print(text, file=out)

        def invalid_rules() -> int:
            errors = rules.load_all()[1]
            for error in errors:
                print(clean(error), file=sys.stderr)
            return 2 if errors else 0

        if args.action == "flags":
            data = reports.flags()
            now = runtime.get().clock.now()
            text = "" if as_json else render.flags_text(data, reports.records_by_ref(), now)
            show(data, text)
            return invalid_rules()
        if args.action == "rules":
            data = reports.rules_data()
            show(data, render.rules_text(data))
            return invalid_rules()
        if args.action == "conflicts":
            data = reports.conflicts()
            show(data, render.conflicts_text(data))
        elif args.action == "worktrees":
            data = worktrees.collect(args.host, args.all)
            show(data, render.worktrees_text(data))
        elif args.action == "status":
            data = status.gather(args.target)
            show(data, render.status_text(data))
        else:
            try:
                data = digest.gather(args.since)
            except ValueError as error:
                print(clean(error), file=sys.stderr)
                return 2
            show(data, render.digest_text(data, args.since))
        return 0
