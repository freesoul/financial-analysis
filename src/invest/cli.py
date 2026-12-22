import argparse
import json
import sys
from pathlib import Path

from .case import parse_iso, replay_report, run_offline_case
from .errors import InvestError
from .evidence import EvidenceCache
from .fixture import DEFAULT_AS_OF
from .report import render_text, report_to_json


def _write_output(payload: str, output: str | None) -> None:
    if output is None:
        sys.stdout.write(payload)
        return
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(payload, encoding="utf-8")
    sys.stderr.write(f"wrote {path}\n")


def _render(report: dict, output_format: str) -> str:
    if output_format == "json":
        return report_to_json(report)
    return render_text(report)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="invest",
        description="Offline-first global investment research engine",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    offline = subparsers.add_parser(
        "offline-case",
        help="Run the milestone 0 offline fixture case",
    )
    offline.add_argument(
        "--as-of",
        default=DEFAULT_AS_OF.isoformat().replace("+00:00", "Z"),
        help="Point-in-time cutoff in ISO-8601 UTC, for example 2026-05-01T00:00:00Z",
    )
    offline.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        dest="output_format",
    )
    offline.add_argument("--output", default=None, help="Write the report to a file")
    offline.add_argument(
        "--cache-dir",
        default=".cache/invest",
        help="Directory for the dated evidence cache",
    )
    offline.add_argument(
        "--recovery-aurora",
        type=float,
        default=None,
        help="Override Aurora's customer recovery assumption (0 to 1)",
    )
    offline.add_argument(
        "--recovery-borealis",
        type=float,
        default=None,
        help="Override Borealis's customer recovery assumption (0 to 1)",
    )

    replay = subparsers.add_parser(
        "replay",
        help="Replay a saved JSON report from its frozen evidence manifest",
    )
    replay.add_argument("report_file", help="Path to a JSON report from offline-case")
    replay.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        dest="output_format",
    )
    replay.add_argument("--output", default=None, help="Write the replayed report to a file")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "offline-case":
            overrides = {}
            if args.recovery_aurora is not None:
                overrides["aurora.recovery_rate"] = args.recovery_aurora
            if args.recovery_borealis is not None:
                overrides["borealis.recovery_rate"] = args.recovery_borealis
            cache = EvidenceCache(Path(args.cache_dir) / "evidence-cache.json")
            report = run_offline_case(
                as_of=parse_iso(args.as_of),
                cache=cache,
                overrides=overrides,
            )
        else:
            report_path = Path(args.report_file)
            report = replay_report(
                json.loads(report_path.read_text(encoding="utf-8"))
            )
        _write_output(_render(report, args.output_format), args.output)
        return 0
    except (InvestError, ValueError, OSError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
