#!/usr/bin/env python3
"""Export JSON Schemas for every protocol event into docs/schema/.

Run from the repository root:

    python scripts/export_schema.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dir_ai.events import EVENT_MODELS  # noqa: E402


def main() -> int:
    out_dir = ROOT / "docs" / "schema"
    out_dir.mkdir(parents=True, exist_ok=True)
    for event_type, model in EVENT_MODELS.items():
        schema = model.model_json_schema()
        target = out_dir / f"{event_type}.schema.json"
        target.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"wrote {target.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
