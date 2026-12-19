"""Domain errors raised by services, mapped to HTTP responses in main.py.

Services are shared by the REST routers, the mail ingestion loop and the MCP
server, so they must not depend on FastAPI's HTTPException.
"""


class DomainError(Exception):
    status_code = 400

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class NotFoundError(DomainError):
    status_code = 404


class ConflictError(DomainError):
    status_code = 409


class ValidationError(DomainError):
    status_code = 400


class UnavailableError(DomainError):
    status_code = 503


class PayloadTooLargeError(DomainError):
    status_code = 413
