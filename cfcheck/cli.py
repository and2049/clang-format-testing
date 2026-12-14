from __future__ import annotations

import argparse
import itertools
import os
import sys
from pathlib import Path

from . import build, corpus, ledger, reduce, report, styles, summary
from .check import Settings, run
from .model import Outcome


def _check(args: argparse.Namespace) -> int:
    style_list = []
    if args.presets:
        style_list += styles.presets(args.presets.split(","))
    for directory in args.style_dir:
        style_list += styles.from_directory(directory)
    if args.random_styles:
        style_list += styles.random_styles(args.seed, args.random_styles)
    if not style_list:
        style_list = styles.presets(["LLVM"])
    cases = itertools.chain.from_iterable(corpus.parse_source(spec) for spec in args.corpus)
    settings = Settings(
        base_binary=os.path.abspath(args.base),
        pr_binary=os.path.abspath(args.pr) if args.pr else None,
        cache_dir=None if args.no_cache else os.path.abspath(args.cache_dir),
        out_dir=os.path.abspath(args.out),
        save_existing=args.save_existing,
    )
    summary = run(settings, cases, style_list, args.pairing, args.jobs)
    known = ledger.Ledger.load(args.ledger) if args.ledger else None
    sources = [spec if not spec.startswith("dir:") else "dir:" + os.path.basename(spec.split(":")[1].rstrip("/")) for spec in args.corpus]
    path = report.write(settings, summary, sources, len(style_list), known, args.subject)
    regressions = sum(1 for r in summary.reports if any(o is Outcome.REGRESSION for o, _ in r.outcomes))
    print(f"{summary.pairs} pairs checked, {regressions} with regressions; report: {os.path.relpath(path)}")
    return 1 if regressions and args.fail_on_regression else 0


def _build(args: argparse.Namespace) -> int:
    try:
        manifest = build.build(os.path.abspath(args.work_dir), args.pr, args.patch, args.jobs)
    except build.BuildError as error:
        print(f"build failed: {error}", file=sys.stderr)
        return 2
    print(f"baseline: {os.path.relpath(manifest.base_binary)}")
    if manifest.pr_binary:
        print(f"change: {os.path.relpath(manifest.pr_binary)}")
    print(f"subject: {report.change_reference(args.pr, args.patch)}")
    return 0


def _corpus_fetch(args: argparse.Namespace) -> int:
    try:
        fetched = corpus.fetch_projects(args.projects, args.dest)
    except corpus.CorpusError as error:
        print(f"corpus fetch failed: {error}", file=sys.stderr)
        return 2
    print(f"fetched {len(fetched)} projects into {args.dest}: {', '.join(fetched) or 'all were up to date'}")
    return 0


def _reduce(args: argparse.Namespace) -> int:
    reduction = reduce.reduce_case_dir(
        args.case_dir,
        os.path.abspath(args.base),
        os.path.abspath(args.pr) if args.pr else None,
        None if args.no_cache else os.path.abspath(args.cache_dir),
        args.oracle,
        args.signature,
        args.max_tests,
    )
    target = reduction.target
    print(f"{target.outcome.value} `{target.oracle}`: `{target.signature}` kept after {reduction.tests} tests")
    print(f"{reduction.text.count(chr(10)) + 1} lines, written to {os.path.join(args.case_dir, 'reduced.cpp')}")
    return 0


def _ledger_update(args: argparse.Namespace) -> int:
    known = ledger.Ledger.load(args.ledger)
    states = ledger.update(known, ledger.observed_failures(args.findings), args.revision)
    known.save(args.ledger)
    for state in ledger.EntryState:
        keys = sorted(key for key, value in states.items() if value is state)
        print(f"{state.value}: {len(keys)}")
        if state is not ledger.EntryState.STILL_PRESENT:
            for oracle, signature in keys:
                print(f"  {oracle}: {signature}")
    return 0


def _summary_template(args: argparse.Namespace) -> int:
    Path(args.output).write_text(summary.template(args.out_dir))
    return 0


def _summary_finish(args: argparse.Namespace) -> int:
    checked = summary.finish(args.form, args.expected, args.out_dir, args.model)
    print(f"agent summary {checked.state.value}" + (f": {checked.reason}" if checked.reason else ""))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cfcheck", description="Oracle-based regression checker for clang-format")
    commands = parser.add_subparsers(dest="command", required=True)

    check = commands.add_parser("check", help="run oracles on a baseline binary and optionally a PR binary")
    check.add_argument("--base", required=True, help="baseline clang-format binary")
    check.add_argument("--pr", help="clang-format binary built with the change under test")
    check.add_argument(
        "--corpus", action="append", required=True, help="dir:PATH[:PREFIX,...], projects:FILE:CHECKOUT_DIR or gen:macros-ns:FIRST:COUNT"
    )
    check.add_argument("--presets", help="comma-separated BasedOnStyle names")
    check.add_argument("--style-dir", action="append", default=[], help="directory of *.yaml styles")
    check.add_argument("--random-styles", type=int, default=0, help="number of seeded random styles")
    check.add_argument("--seed", type=int, default=0)
    check.add_argument("--pairing", choices=("product", "cycle"), default="product")
    check.add_argument("--out", default="work/run")
    check.add_argument("--cache-dir", default="work/cache")
    check.add_argument("--no-cache", action="store_true")
    check.add_argument("--save-existing", action="store_true", help="also save artifacts for violations present in both binaries")
    check.add_argument("--fail-on-regression", action="store_true")
    check.add_argument("--ledger", help="known-failures file used to annotate existing violations")
    check.add_argument("--subject", help="description of the change under test, shown in the report")
    check.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    check.set_defaults(handler=_check)

    builder = commands.add_parser("build", help="build baseline and PR clang-format binaries from an LLVM checkout")
    builder.add_argument("--work-dir", default="work/llvm", help="holds the source clone, build tree and binaries")
    change = builder.add_mutually_exclusive_group()
    change.add_argument("--pr", type=int, help="llvm-project pull request number")
    change.add_argument("--patch", help="local patch file to apply instead of a pull request")
    builder.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    builder.set_defaults(handler=_build)

    corpus_parser = commands.add_parser("corpus", help="manage the pinned project corpus")
    corpus_commands = corpus_parser.add_subparsers(dest="corpus_command", required=True)
    corpus_fetch = corpus_commands.add_parser("fetch", help="check out every project at its pinned commit")
    corpus_fetch.add_argument("--projects", default="corpus/projects.json")
    corpus_fetch.add_argument("--dest", default="work/corpus")
    corpus_fetch.set_defaults(handler=_corpus_fetch)

    reducer = commands.add_parser("reduce", help="shrink a saved case while its finding keeps the same outcome")
    reducer.add_argument("case_dir", help="a cases/<id> directory written by check")
    reducer.add_argument("--base", required=True)
    reducer.add_argument("--pr")
    reducer.add_argument("--oracle")
    reducer.add_argument("--signature")
    reducer.add_argument("--max-tests", type=int, default=2000)
    reducer.add_argument("--cache-dir", default="work/cache")
    reducer.add_argument("--no-cache", action="store_true")
    reducer.set_defaults(handler=_reduce)

    ledger_parser = commands.add_parser("ledger", help="maintain the record of failures already present on main")
    ledger_commands = ledger_parser.add_subparsers(dest="ledger_command", required=True)
    ledger_update = ledger_commands.add_parser("update", help="merge the baseline failures of a check run into the ledger")
    ledger_update.add_argument("--findings", required=True, help="findings.jsonl written by check")
    ledger_update.add_argument("--ledger", default="known-failures.yaml")
    ledger_update.add_argument("--revision", required=True, help="llvm-project commit of the baseline binary")
    ledger_update.set_defaults(handler=_ledger_update)

    summary_parser = commands.add_parser("summary", help="prepare and check the optional agent-written summary")
    summary_commands = summary_parser.add_subparsers(dest="summary_command", required=True)
    summary_template = summary_commands.add_parser("template", help="write the form an agent fills in")
    summary_template.add_argument("--out-dir", required=True, help="directory holding the report and the per-corpus findings")
    summary_template.add_argument("--output", required=True)
    summary_template.set_defaults(handler=_summary_template)
    summary_finish = summary_commands.add_parser("finish", help="check a filled-in form and rewrite issue.md with it")
    summary_finish.add_argument("--form", required=True, help="the form after the agent ran")
    summary_finish.add_argument("--expected", required=True, help="the form as it was handed out")
    summary_finish.add_argument("--out-dir", required=True)
    summary_finish.add_argument("--model", required=True)
    summary_finish.set_defaults(handler=_summary_finish)

    args = parser.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    sys.exit(main())
