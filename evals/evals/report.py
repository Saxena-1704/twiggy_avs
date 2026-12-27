from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import RunReport


def _json_default(value: Any) -> Any:
    return str(value)


def write_json(report: RunReport, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report.to_dict(), indent=2, ensure_ascii=False, default=_json_default) + "\n", encoding="utf-8")


def render_markdown(report: RunReport) -> str:
    s = report.summary
    lines: list[str] = []
    lines.append(f"# Twiggy Genie Eval Report ({report.run_id})")
    lines.append("")
    lines.append(f"- Created: {report.created_at}")
    lines.append(f"- Dataset: `{report.dataset.get('path')}`")
    lines.append(f"- Dataset SHA256: `{report.dataset.get('sha256')}`")
    lines.append(f"- Base URL: `{report.config.get('base_url')}`")
    lines.append(f"- Selected cases: {s.get('selected_cases')} ({', '.join(map(str, report.selected_case_ids))})")
    lines.append(f"- Task success rate: {s.get('task_success_rate')}")
    lines.append(f"- Success rate (excluding infra): {s.get('task_success_rate_excluding_infra')}")
    lines.append(f"- Constraint violations: {s.get('constraint_violation_count')}")
    lines.append(f"- Avg tool calls/task: {s.get('average_tool_calls_per_task')}")
    lines.append(f"- Avg latency ms: {s.get('average_latency_ms')}")
    lines.append(f"- Avg wall latency ms: {s.get('average_wall_latency_ms')}")
    lines.append(f"- Usage available: {s.get('usage_available')}")
    lines.append(f"- Tokens (prompt/completion/total): {s.get('total_prompt_tokens')}/{s.get('total_completion_tokens')}/{s.get('total_tokens')}")
    lines.append(f"- Estimated cost USD: {s.get('estimated_cost_usd')}")
    if s.get("cost_note"):
        lines.append(f"- Cost note: {s.get('cost_note')}")
    lines.append(f"- Models: {', '.join(s.get('models') or []) or 'n/a'}")
    lines.append("")
    lines.append("## Constraint violations by type")
    lines.append("")
    by_type = s.get("constraint_violations_by_type") or {}
    if by_type:
        for k, v in by_type.items():
            lines.append(f"- {k}: {v}")
    else:
        lines.append("- none")
    lines.append("")
    lines.append("## Cases")
    lines.append("")
    lines.append("| ID | Status | Outcome | Tool calls | Latency ms | Tokens(p/c) | Violations | Failure reasons |")
    lines.append("|---:|:------:|:--------|-----------:|-----------:|:-----------:|-----------:|-----------------|")
    for c in report.cases:
        usage = c.usage or {}
        p = usage.get('prompt_tokens')
        comp = usage.get('completion_tokens')
        toks = "n/a" if p is None and comp is None else f"{p}/{comp}"
        reasons = "; ".join(c.failure_reasons)[:180].replace("|", "/")
        lines.append(
            f"| {c.case_id} | {c.status} | {c.outcome} | {c.tool_call_count} | {c.latency_ms if c.latency_ms is not None else ''} | {toks} | {len(c.violations)} | {reasons} |"
        )
    lines.append("")
    failures = [c for c in report.cases if not c.passed]
    lines.append("## Failures")
    lines.append("")
    if not failures:
        lines.append("None.")
    else:
        for c in failures:
            lines.append(f"### Case {c.case_id} ({c.status})")
            lines.append("")
            lines.append(f"- Intent: {c.text}")
            lines.append(f"- Expect: `{json.dumps(c.expect, ensure_ascii=False)}`")
            lines.append(f"- Reasons: {'; '.join(c.failure_reasons) or 'n/a'}")
            if c.violations:
                lines.append("- Violations:")
                for v in c.violations:
                    lines.append(f"  - [{v.type}] {v.detail}")
            lines.append("")
    return "\n".join(lines) + "\n"


def write_markdown(report: RunReport, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_markdown(report), encoding="utf-8")
