"""Normalize supplier category labels while keeping their raw payload available."""
from __future__ import annotations

import ast
import json
from typing import Any


def category_label(value: Any, *, limit: int = 240) -> str:
    if isinstance(value, str):
        value = value.strip()
        # Existing rows may contain a Python dict repr written by an older adapter.
        if value.startswith("{") and value.endswith("}") and len(value) <= 16_384:
            try:
                value = json.loads(value)
            except ValueError:
                try:
                    value = ast.literal_eval(value)
                except (SyntaxError, ValueError, RecursionError):
                    return ""
    if isinstance(value, dict):
        parents = value.get("parents") or []
        if isinstance(parents, dict):
            parents = parents.get("elem") or []
        if isinstance(parents, dict):
            parents = [parents]
        current = value.get("current") or value
        entries = [*parents, current] if isinstance(parents, list) else [current]
        parts = []
        for entry in entries:
            name = entry.get("name") if isinstance(entry, dict) else entry
            if isinstance(name, str) and name.strip() and (not parts or parts[-1] != name.strip()):
                parts.append(name.strip())
        return " > ".join(parts)[:limit].rstrip()
    return value[:limit].rstrip() if isinstance(value, str) else ""
