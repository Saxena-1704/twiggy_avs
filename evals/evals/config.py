from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence


DEFAULT_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_DATASET = Path(__file__).resolve().parents[2] / "twiggy_genie_v1_dataset" / "intents.json"
DEFAULT_OUT = Path(__file__).resolve().parents[1] / "reports"
# Curated 25 covering every expectation type and required risk areas.
DEFAULT_IDS = list(range(1, 26))


def _parse_ids(raw: str | None) -> list[int] | None:
    if raw is None:
        return None
    ids: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            ids.extend(range(int(a), int(b) + 1))
        else:
            ids.append(int(part))
    out: list[int] = []
    seen: set[int] = set()
    for i in ids:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


@dataclass(slots=True)
class EvalConfig:
    base_url: str = DEFAULT_BASE_URL
    dataset_path: Path = DEFAULT_DATASET
    out_dir: Path = DEFAULT_OUT
    ids: list[int] | None = None
    all_cases: bool = False
    limit: int | None = None
    allow_small_sample: bool = False
    timeout_s: float = 120.0
    confirm_policy: str = "never"  # never|always
    fail_fast: bool = False
    dry_run: bool = False
    price_input_per_1m: float | None = None
    price_output_per_1m: float | None = None
    max_retries: int = 2
    retry_backoff_s: float = 2.0

    def selected_ids(self, available_ids: Sequence[int]) -> list[int]:
        available = list(available_ids)
        if self.all_cases:
            ids = available
        elif self.ids:
            wanted = set(self.ids)
            ids = [i for i in available if i in wanted]
            missing = [i for i in self.ids if i not in set(available)]
            if missing:
                raise ValueError(f"Requested intent IDs not found in dataset: {missing}")
        else:
            ids = [i for i in available if i in set(DEFAULT_IDS)]
        if self.limit is not None:
            ids = ids[: self.limit]
        if len(ids) < 25 and not self.allow_small_sample and not self.dry_run:
            raise ValueError(
                f"Selected {len(ids)} intents but M6 requires at least 25. "
                "Pass --allow-small-sample only for debugging."
            )
        return ids


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Run Twiggy Genie end-to-end evals (M6).")
    p.add_argument("--base-url", default=DEFAULT_BASE_URL)
    p.add_argument("--dataset", default=str(DEFAULT_DATASET))
    p.add_argument("--out", default=str(DEFAULT_OUT))
    p.add_argument("--ids", default=None, help="Comma/range list, e.g. 1-25 or 1,2,5")
    p.add_argument("--all", action="store_true", help="Run all intents in dataset")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--allow-small-sample", action="store_true")
    p.add_argument("--timeout-s", type=float, default=120.0)
    p.add_argument("--confirm-policy", choices=["never", "always"], default="never")
    p.add_argument("--fail-fast", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--price-input-per-1m", type=float, default=None)
    p.add_argument("--price-output-per-1m", type=float, default=None)
    p.add_argument("--max-retries", type=int, default=2)
    p.add_argument("--retry-backoff-s", type=float, default=2.0)
    return p


def config_from_args(argv: Sequence[str] | None = None) -> EvalConfig:
    args = build_arg_parser().parse_args(argv)
    return EvalConfig(
        base_url=args.base_url.rstrip("/"),
        dataset_path=Path(args.dataset),
        out_dir=Path(args.out),
        ids=_parse_ids(args.ids),
        all_cases=bool(args.all),
        limit=args.limit,
        allow_small_sample=bool(args.allow_small_sample),
        timeout_s=float(args.timeout_s),
        confirm_policy=args.confirm_policy,
        fail_fast=bool(args.fail_fast),
        dry_run=bool(args.dry_run),
        price_input_per_1m=args.price_input_per_1m,
        price_output_per_1m=args.price_output_per_1m,
        max_retries=int(args.max_retries),
        retry_backoff_s=float(args.retry_backoff_s),
    )
