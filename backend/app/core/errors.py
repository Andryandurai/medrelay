"""Domain errors: one base class whose `status_code` is the HTTP status the API returns for it.

Services raise these (or their own subclasses); app.api.deps maps any of them to an HTTPException with the
message as `detail`, so every router answers a business-rule failure the same way.
"""

from __future__ import annotations


class DomainError(Exception):
    """A business-rule failure; `status_code` is the HTTP status to return (409 unless a subclass says otherwise)."""

    status_code = 409


class NotFoundError(DomainError):
    """The resource does not exist, or is outside the caller's scope (404)."""

    status_code = 404


class ForbiddenError(DomainError):
    """The caller may not perform this action (403)."""

    status_code = 403


class BadRequestError(DomainError):
    """The request is well-formed but its values are not acceptable (422)."""

    status_code = 422


class ConflictError(DomainError):
    """The action conflicts with the current state of the resource (409)."""

    status_code = 409
