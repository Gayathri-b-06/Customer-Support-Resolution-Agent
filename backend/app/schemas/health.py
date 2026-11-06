"""Response shape returned by the health endpoint, including its unhealthy result."""

from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: Literal["healthy", "unhealthy"]
    database: Literal["ok", "fail"]
    mock_service: Literal["ok", "fail"]
