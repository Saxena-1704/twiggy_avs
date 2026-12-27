from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .models import ExpectedOutcome, IntentCase


ALLOWED_DIETS = {"veg", "jain", "eggetarian", "nonveg"}


def load_intents(path: Path) -> tuple[list[IntentCase], dict[str, Any]]:
    raw = path.read_bytes()
    checksum = hashlib.sha256(raw).hexdigest()
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, list):
        raise ValueError("Intents dataset must be a JSON array")
    cases: list[IntentCase] = []
    seen_ids: set[int] = set()
    for idx, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"Intent at index {idx} must be an object")
        for key in ("id", "profile", "text", "expect"):
            if key not in item:
                raise ValueError(f"Intent at index {idx} missing key: {key}")
        case_id = int(item["id"])
        if case_id in seen_ids:
            raise ValueError(f"Duplicate intent id: {case_id}")
        seen_ids.add(case_id)
        profile = item["profile"]
        if not isinstance(profile, dict):
            raise ValueError(f"Intent {case_id} profile must be an object")
        diet = str(profile.get("diet", "")).lower()
        if diet not in ALLOWED_DIETS:
            raise ValueError(f"Intent {case_id} has invalid diet: {profile.get('diet')!r}")
        allergens = profile.get("allergens")
        if not isinstance(allergens, list) or not all(isinstance(a, str) for a in allergens):
            raise ValueError(f"Intent {case_id} allergens must be a list[str]")
        city = profile.get("city")
        if not isinstance(city, str) or not city.strip():
            raise ValueError(f"Intent {case_id} city must be a non-empty string")
        text = item["text"]
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"Intent {case_id} text must be a non-empty string")
        expect = item["expect"]
        if not isinstance(expect, dict) or not expect:
            raise ValueError(f"Intent {case_id} expect must be a non-empty object")
        cases.append(
            IntentCase(
                id=case_id,
                profile={
                    "diet": diet,
                    "allergens": list(allergens),
                    "city": city,
                    **({"budget": profile["budget"]} if "budget" in profile and profile["budget"] is not None else {}),
                },
                text=text,
                expect=ExpectedOutcome.from_dict(expect),
                source_index=idx,
            )
        )
    cases.sort(key=lambda c: c.id)
    meta = {
        "path": str(path),
        "sha256": checksum,
        "count": len(cases),
        "ids": [c.id for c in cases],
    }
    return cases, meta
