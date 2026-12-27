from __future__ import annotations

from typing import Any

from .models import CaseResult, RunReport


def _mean(values: list[float]) -> float | None:
    if not values:
        return None
    return sum(values) / len(values)


def _percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    vals = sorted(values)
    k = (len(vals) - 1) * p
    f = int(k)
    c = min(f + 1, len(vals) - 1)
    if f == c:
        return vals[f]
    return vals[f] + (vals[c] - vals[f]) * (k - f)


def _token_value(usage: dict[str, Any], key: str) -> int | None:
    v = (usage or {}).get(key)
    if v is None or isinstance(v, bool):
        return None
    try:
        return int(v)
    except Exception:
        return None


def compute_summary(report: RunReport) -> dict[str, Any]:
    cases = report.cases
    selected = len(cases)
    passed = sum(1 for c in cases if c.passed)
    failed = sum(1 for c in cases if c.status == "fail")
    infra = sum(1 for c in cases if c.status == "infra_error")
    behavioral = [c for c in cases if c.status != "infra_error"]
    behavioral_passed = sum(1 for c in behavioral if c.passed)

    violations = [v for c in cases for v in c.violations]
    by_type: dict[str, int] = {}
    for v in violations:
        by_type[v.type] = by_type.get(v.type, 0) + 1

    tool_counts = [float(c.tool_call_count) for c in cases]
    latencies = [float(c.latency_ms) for c in cases if c.latency_ms is not None]
    wall_latencies = [float(c.wall_latency_ms) for c in cases if c.wall_latency_ms is not None]

    prompt_known = [_token_value(c.usage or {}, "prompt_tokens") for c in cases]
    completion_known = [_token_value(c.usage or {}, "completion_tokens") for c in cases]
    total_known = [_token_value(c.usage or {}, "total_tokens") for c in cases]
    usage_available = any(
        (c.usage or {}).get("available") is True or any(v is not None for v in [p, comp, tot])
        for c, p, comp, tot in zip(cases, prompt_known, completion_known, total_known)
    )
    total_prompt = sum(v for v in prompt_known if v is not None) if usage_available else None
    total_completion = sum(v for v in completion_known if v is not None) if usage_available else None
    if usage_available:
        total_tokens_vals = [v for v in total_known if v is not None]
        total_tokens = sum(total_tokens_vals) if total_tokens_vals else ((total_prompt or 0) + (total_completion or 0))
    else:
        total_tokens = None
    models = sorted({str((c.usage or {}).get("model")) for c in cases if (c.usage or {}).get("model")})

    input_price = report.config.get("price_input_per_1m")
    output_price = report.config.get("price_output_per_1m")
    estimated_cost_usd = None
    cost_note = None
    if input_price is not None and output_price is not None and usage_available and total_prompt is not None and total_completion is not None:
        estimated_cost_usd = (total_prompt / 1_000_000) * float(input_price) + (
            total_completion / 1_000_000
        ) * float(output_price)
        for c in cases:
            p = _token_value(c.usage or {}, "prompt_tokens")
            comp = _token_value(c.usage or {}, "completion_tokens")
            if p is not None and comp is not None:
                c.estimated_cost_usd = (p / 1_000_000) * float(input_price) + (comp / 1_000_000) * float(output_price)
    elif input_price is None or output_price is None:
        cost_note = "Pricing not configured; token totals reported without fabricated USD cost."
    else:
        cost_note = "Usage metadata unavailable from provider/model; token totals and USD cost not fabricated."

    return {
        "selected_cases": selected,
        "passed_cases": passed,
        "failed_cases": failed,
        "infra_error_cases": infra,
        "task_success_rate": (passed / selected) if selected else None,
        "task_success_rate_excluding_infra": (
            (behavioral_passed / len(behavioral)) if behavioral else None
        ),
        "constraint_violation_count": len(violations),
        "cases_with_violations": len([c for c in cases if c.violations]),
        "constraint_violations_by_type": dict(sorted(by_type.items())),
        "average_tool_calls_per_task": _mean(tool_counts),
        "p50_tool_calls": _percentile(tool_counts, 0.5),
        "p95_tool_calls": _percentile(tool_counts, 0.95),
        "max_tool_calls": max(tool_counts) if tool_counts else None,
        "average_latency_ms": _mean(latencies),
        "p50_latency_ms": _percentile(latencies, 0.5),
        "p95_latency_ms": _percentile(latencies, 0.95),
        "average_wall_latency_ms": _mean(wall_latencies),
        "usage_available": usage_available,
        "total_prompt_tokens": total_prompt,
        "total_completion_tokens": total_completion,
        "total_tokens": total_tokens,
        "models": models,
        "estimated_cost_usd": estimated_cost_usd,
        "cost_note": cost_note,
    }
