"""Print the runtime-generated OpenAPI document as YAML (for diffing against docs/API_SPECIFICATION.yaml)."""

import os
import pathlib
import sys

import yaml

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://unused@localhost/unused")

from app.main import create_app

yaml.safe_dump(create_app().openapi(), sys.stdout, allow_unicode=True, sort_keys=False)
