import json
from typing import Any


def build_messages(prompt: str, schema: dict[str, Any]) -> list[dict[str, str]]:
    # The grammar forces compact JSON. A spaced schema in the prompt gave wrong values (Phase 1).
    compact = json.dumps(schema, separators=(",", ":"), ensure_ascii=False)
    system = f"Answer only with compact JSON (no spaces) that matches this schema:\n{compact}"
    return [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
