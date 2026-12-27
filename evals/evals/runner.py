from __future__ import annotations

import hashlib
import json
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .adapter import GenieAdapter
from .adapters.http_sse import HttpSseGenieAdapter
from .assertions import evaluate_case
from .config import EvalConfig, config_from_args
from .dataset import load_intents
from .models import CaseResult, RunReport, Violation
from .report import write_json, write_markdown
from .scoring import compute_summary


def _token_fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]


def _git_short_sha(cwd: Path) -> str | None:
    try:
        out = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=str(cwd), text=True, stderr=subprocess.DEVNULL)
        return out.strip() or None
    except Exception:
        return None


def _safe_json(value: Any) -> Any:
    try:
        json.dumps(value)
        return value
    except Exception:
        return json.loads(json.dumps(value, default=str))


def _redact_trace(trace: dict[str, Any]) -> dict[str, Any]:
    # Trace already has no Authorization header; keep it that way.
    return trace


def run_evals(config: EvalConfig, *, adapter: GenieAdapter | None = None) -> RunReport:
    cases, dataset_meta = load_intents(config.dataset_path)
    selected_ids = config.selected_ids([c.id for c in cases])
    selected = [c for c in cases if c.id in set(selected_ids)]
    run_ts = datetime.now(timezone.utc)
    run_id = run_ts.strftime("%Y%m%dT%H%M%SZ")
    git_sha = _git_short_sha(Path.cwd())
    if git_sha:
        run_id = f"{run_id}_{git_sha}"

    report = RunReport(
        run_id=run_id,
        created_at=run_ts.isoformat(),
        config={
            "base_url": config.base_url,
            "dataset_path": str(config.dataset_path),
            "out_dir": str(config.out_dir),
            "ids": config.ids,
            "all_cases": config.all_cases,
            "confirm_policy": config.confirm_policy,
            "timeout_s": config.timeout_s,
            "max_retries": config.max_retries,
            "retry_backoff_s": config.retry_backoff_s,
            "price_input_per_1m": config.price_input_per_1m,
            "price_output_per_1m": config.price_output_per_1m,
            "dry_run": config.dry_run,
        },
        dataset=dataset_meta,
        selected_case_ids=selected_ids,
        summary={},
        cases=[],
    )

    if config.dry_run:
        report.summary = {
            "dry_run": True,
            "selected_cases": len(selected),
            "selected_case_ids": selected_ids,
            "dataset_sha256": dataset_meta["sha256"],
        }
        return report

    owns_adapter = adapter is None
    if adapter is None:
        adapter = HttpSseGenieAdapter(config.base_url, timeout_s=config.timeout_s)

    try:
        try:
            health = adapter.health()
        except Exception as exc:
            raise RuntimeError(f"Health check failed for {config.base_url}/health: {exc}") from exc
        report.config["health"] = _safe_json(health)

        for case in selected:
            started = time.perf_counter()
            case_result = CaseResult(
                case_id=case.id,
                profile=case.profile,
                text=case.text,
                expect=case.expect.to_dict(),
                status="fail",
                passed=False,
            )
            try:
                token_resp = adapter.create_eval_token(case.profile)
                token = str(token_resp.get("token") or "")
                if not token:
                    raise RuntimeError("eval token response missing token")
                case_result.token_fingerprint = _token_fingerprint(token)
                conversation_id = str(uuid.uuid4())
                case_result.conversation_id = conversation_id

                trace = None
                last_err: Exception | None = None
                for attempt in range(config.max_retries + 1):
                    try:
                        trace = adapter.run_turn(token=token, conversation_id=conversation_id, message=case.text)
                        # Retry infra-level transport/server failures where no useful SSE was produced.
                        infra = trace.http_status >= 500 or (trace.http_status == 0 and trace.error)
                        if infra and attempt < config.max_retries:
                            time.sleep(config.retry_backoff_s * (attempt + 1))
                            continue
                        break
                    except Exception as exc:
                        last_err = exc
                        if attempt < config.max_retries:
                            time.sleep(config.retry_backoff_s * (attempt + 1))
                            continue
                        raise
                if trace is None:
                    raise RuntimeError(f"No trace produced: {last_err}")

                # Optional confirmation policy. Default never for this dataset.
                if config.confirm_policy == "always" and trace.previews and not trace.orders:
                    preview = trace.previews[-1]
                    cid = preview.get("confirmation_id")
                    if cid:
                        confirm_trace = adapter.run_turn(
                            token=token,
                            conversation_id=conversation_id,
                            message="",
                            confirmation={
                                "confirmation_id": cid,
                                "approved": True,
                                "high_value_acknowledged": bool(preview.get("requires_high_value_ack")),
                            },
                        )
                        # merge as a second turn for evidence
                        trace.frames.extend(confirm_trace.frames)
                        trace.tool_calls.extend(confirm_trace.tool_calls)
                        trace.tool_results.extend(confirm_trace.tool_results)
                        trace.carts.extend(confirm_trace.carts)
                        trace.previews.extend(confirm_trace.previews)
                        trace.clarifications.extend(confirm_trace.clarifications)
                        trace.orders.extend(confirm_trace.orders)
                        trace.errors.extend(confirm_trace.errors)
                        trace.tokens_text += "\n" + confirm_trace.tokens_text
                        trace.wall_latency_ms += confirm_trace.wall_latency_ms
                        if confirm_trace.done:
                            trace.done = confirm_trace.done

                cart_snapshot = adapter.get_cart(token=token)
                orders_snapshot = adapter.list_orders(token=token)
                case_result.cart_snapshot = _safe_json(cart_snapshot)
                case_result.orders_snapshot = _safe_json(orders_snapshot)
                case_result.trace = _redact_trace(_safe_json(trace.to_dict()))

                done = trace.done or {}
                usage = done.get("usage") if isinstance(done.get("usage"), dict) else {"available": False, "prompt_tokens": None, "completion_tokens": None, "total_tokens": None}
                if "available" not in usage:
                    usage = {
                        "available": any(usage.get(k) is not None for k in ("prompt_tokens","completion_tokens","total_tokens")),
                        "prompt_tokens": usage.get("prompt_tokens"),
                        "completion_tokens": usage.get("completion_tokens"),
                        "total_tokens": usage.get("total_tokens"),
                        **{k:v for k,v in usage.items() if k not in {"prompt_tokens","completion_tokens","total_tokens"}},
                    }
                case_result.usage = usage
                case_result.latency_ms = int(done.get("latency_ms")) if done.get("latency_ms") is not None else None
                case_result.wall_latency_ms = int(trace.wall_latency_ms)
                case_result.tool_call_count = int(done.get("tool_call_count") or len(trace.tool_calls))

                # Infra error classification.
                if trace.http_status >= 500 or trace.http_status == 0:
                    case_result.status = "infra_error"
                    case_result.passed = False
                    case_result.failure_reasons.append(trace.error or f"HTTP {trace.http_status}")
                    case_result.violations.append(Violation("infra_error", case_result.failure_reasons[-1], severity="high"))
                else:
                    violations, notes, outcome = evaluate_case(
                        expect=case.expect,
                        profile=case.profile,
                        trace=trace,
                        cart_snapshot=cart_snapshot,
                        orders_snapshot=orders_snapshot,
                    )
                    case_result.violations = violations
                    case_result.notes.extend(notes)
                    case_result.outcome = outcome
                    case_result.failure_reasons = [v.detail for v in violations]
                    case_result.passed = len(violations) == 0
                    case_result.status = "pass" if case_result.passed else "fail"

            except Exception as exc:
                case_result.status = "infra_error"
                case_result.passed = False
                case_result.failure_reasons.append(f"{type(exc).__name__}: {exc}")
                case_result.violations.append(Violation("infra_error", case_result.failure_reasons[-1], severity="high"))
            finally:
                case_result.notes.append(f"case_wall_ms={int((time.perf_counter() - started) * 1000)}")
                report.cases.append(case_result)
            if config.fail_fast and not case_result.passed:
                break

        report.summary = compute_summary(report)
        return report
    finally:
        if owns_adapter:
            close = getattr(adapter, "close", None)
            if callable(close):
                close()


def write_report(report: RunReport, out_dir: Path) -> dict[str, str]:
    run_dir = out_dir / "runs"
    run_dir.mkdir(parents=True, exist_ok=True)
    json_path = run_dir / f"{report.run_id}.json"
    md_path = run_dir / f"{report.run_id}.md"
    latest_json = out_dir / "latest.json"
    latest_md = out_dir / "latest.md"
    write_json(report, json_path)
    write_markdown(report, md_path)
    write_json(report, latest_json)
    write_markdown(report, latest_md)
    return {
        "json": str(json_path),
        "markdown": str(md_path),
        "latest_json": str(latest_json),
        "latest_markdown": str(latest_md),
    }


def main(argv: list[str] | None = None) -> int:
    config = config_from_args(argv)
    report = run_evals(config)
    paths = write_report(report, config.out_dir)
    summary = report.summary
    print(json.dumps({"run_id": report.run_id, "summary": summary, "paths": paths}, ensure_ascii=False))
    # Non-zero exit on failures/infra errors for CI usefulness.
    if summary.get("dry_run"):
        return 0
    failed = int(summary.get("failed_cases") or 0) + int(summary.get("infra_error_cases") or 0)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
