"""Domain errors mapped to HTTP responses in app/api/errors.py."""


class DomainError(Exception):
    code = "domain_error"
    status_code = 400

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotFound(DomainError):
    code = "not_found"
    status_code = 404


class InvalidTransition(DomainError):
    code = "invalid_transition"
    status_code = 409


class NotReady(DomainError):
    code = "not_ready"
    status_code = 503
