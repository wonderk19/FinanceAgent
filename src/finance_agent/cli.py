from __future__ import annotations

import argparse
from pathlib import Path

from .pipeline import run_analysis


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Analyze invoice files and generate charts.")
    parser.add_argument("--input", required=True, help="Folder that contains invoice exports.")
    parser.add_argument("--output", default="output", help="Folder for generated reports and charts.")
    parser.add_argument("--config", help="Optional JSON config file with vendor and grocery rules.")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    records, _analysis = run_analysis(args.input, args.output, args.config)

    print(f"Processed {len(records)} invoice(s).")
    print(f"Reports written to: {Path(args.output).resolve()}")


if __name__ == "__main__":
    main()
