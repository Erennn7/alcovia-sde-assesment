from typing import Literal

ErrorCode = Literal["forbidden", "not_found", "invalid_request", "needs_clarification"]


class ToolError(Exception):
    """A refusal, returned as {"ok": false, "error": {"code", "message"}}. The message is read by a model."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
