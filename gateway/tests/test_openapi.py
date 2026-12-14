import json
from pathlib import Path

from gateway.api.main import create_app
from gateway.config import Settings

SNAPSHOT = Path(__file__).parents[2] / "web/openapi.json"


def test_web_types_come_from_the_current_api():
    # The web app's TypeScript types are generated from this file (make types).
    api = create_app(Settings(_env_file=None)).openapi()
    assert json.loads(SNAPSHOT.read_text()) == api, "API changed: run make types"


def test_stream_events_are_in_the_contract():
    schemas = create_app(Settings(_env_file=None)).openapi()["components"]["schemas"]
    assert {"PathEvent", "TokenEvent", "ErrorEvent", "GenerateResponse", "BenchSummary"} <= set(
        schemas
    )
