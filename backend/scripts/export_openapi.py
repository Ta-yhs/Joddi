"""Export the live FastAPI OpenAPI schema to stdout or a target YAML/JSON file."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

from finora.main import create_app


def main() -> None:
    app = create_app()
    schema = app.openapi()

    if len(sys.argv) > 1:
        output_path = Path(sys.argv[1])
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if output_path.suffix in {".yaml", ".yml"}:
            output_path.write_text(yaml.safe_dump(schema, sort_keys=False), encoding="utf-8")
        else:
            output_path.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")
        print(f"Exported OpenAPI schema to {output_path}")
    else:
        print(yaml.safe_dump(schema, sort_keys=False))


if __name__ == "__main__":
    main()
