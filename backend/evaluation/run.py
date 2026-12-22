"""Command line: ``uv run python -m evaluation.run --mode fake`` (CI) or ``--mode real`` (manual, uses your key).

Writes ``evaluation/results/<mode>-<timestamp>.json`` and ``latest-<mode>.json`` / ``latest-<mode>.md``.
Exit code 1 when a metric is below ``--min-rate`` (default 1.0 for fake, 0 for real).
"""
import argparse
import json
from datetime import datetime
from pathlib import Path

from evaluation.metrics import summarize, to_markdown
from evaluation.runner import run_all

RESULTS = Path(__file__).resolve().parent / "results"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate the HR Assistant agent.")
    parser.add_argument("--mode", choices=["fake", "real"], default="fake")
    parser.add_argument("--only", nargs="*", help="run only these case ids")
    parser.add_argument("--delay", type=float, default=4.0, help="seconds between cases in real mode")
    parser.add_argument("--min-rate", type=float, default=None, help="fail if any metric is below this (0-1)")
    parser.add_argument("--out", type=Path, default=RESULTS)
    args = parser.parse_args(argv)

    model = None
    if args.mode == "real":
        from hrms.config import get_settings

        settings = get_settings()
        if settings.llm_api_key is None:
            print("LLM_API_KEY is not set. Add it to your .env first (see .env.example).")
            return 2
        model = settings.llm_model

    outcomes = run_all(args.mode, args.only, args.delay)
    summary = summarize(outcomes)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    payload = {"mode": args.mode, "model": model, "run_at": stamp, **summary}
    args.out.mkdir(parents=True, exist_ok=True)
    file_stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    (args.out / f"{args.mode}-{file_stamp}.json").write_text(text, encoding="utf-8")
    (args.out / f"latest-{args.mode}.json").write_text(text, encoding="utf-8")
    report = to_markdown(summary, args.mode, stamp, model)
    (args.out / f"latest-{args.mode}.md").write_text(report, encoding="utf-8")
    print(report)

    minimum = args.min_rate if args.min_rate is not None else (1.0 if args.mode == "fake" else 0.0)
    low = [n for n, m in summary["metrics"].items() if m["rate"] is not None and m["rate"] < minimum]
    if low:
        print("Below the minimum rate:", ", ".join(low))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
