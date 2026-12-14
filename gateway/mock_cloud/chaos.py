from typing import Literal

from pydantic import BaseModel, Field


class Chaos(BaseModel):
    """Failure injection for the mock cloud (spec 8.5)."""

    failure_rate: float = Field(0.0, ge=0.0, le=1.0)
    latency_ms: int = Field(0, ge=0, le=60_000)
    failure_type: Literal["503", "429", "timeout", "invalid_json"] = "503"
