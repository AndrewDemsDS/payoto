"""One error shape for the whole API: {"error": {"code", "message", "details"}}."""


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict | None = None):
        self.status, self.code, self.message, self.details = status, code, message, details or {}


def not_found(what: str) -> AppError:
    return AppError(404, "NOT_FOUND", f"{what} not found")


def forbidden(message: str = "Not allowed for this company") -> AppError:
    return AppError(403, "FORBIDDEN", message)


def invalid(code: str, message: str, **details) -> AppError:
    return AppError(422, code, message, details)


def conflict(code: str, message: str) -> AppError:
    return AppError(409, code, message)
