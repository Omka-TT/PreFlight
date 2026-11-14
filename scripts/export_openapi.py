"""Сохраняет схему OpenAPI бэкенда в packages/shared/openapi.json.

Запуск из каталога apps/api (venv активирован):
    python ../../scripts/export_openapi.py
Сервер и база для этого не нужны. Затем из корня: npm run generate:api
"""

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))

from app.main import app  # noqa: E402

OUTPUT = REPO_ROOT / "packages" / "shared" / "openapi.json"


def main() -> None:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    schema = json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True)
    OUTPUT.write_text(schema + "\n", encoding="utf-8", newline="\n")
    print(f"OpenAPI: {OUTPUT}")


if __name__ == "__main__":
    main()
