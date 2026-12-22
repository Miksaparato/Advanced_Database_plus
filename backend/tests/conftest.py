from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[1]
FIXTURE = BACKEND_DIR / "fixtures" / "demo_db.json"


def make_settings(**overrides) -> Settings:
    values = {
        "data_mode": "json",
        "fixture_path": FIXTURE,
        "state_file": None,
        "cors_origins": "",
    }
    values.update(overrides)
    return Settings(**values)


@pytest.fixture()
def client():
    app = create_app(make_settings())
    with TestClient(app) as test_client:
        yield test_client
