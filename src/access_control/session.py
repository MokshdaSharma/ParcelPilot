"""Session identity for access control.

The session object is the single source of truth for who is making
a request. It is created at login/persona-selection time and threaded
through every tool call. Business logic must never trust an account_id
argument from the LLM — it must use session.account_id for customer roles.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel


class Role(str, Enum):
    """User roles — determines data access scope."""
    CUSTOMER = "customer"
    INTERNAL = "internal"


class Session(BaseModel):
    """Immutable session identity created at login time.

    Rationale: Using a pydantic model ensures the session is validated
    at creation and immutable during use, preventing runtime tampering.
    """
    role: Role
    account_id: Optional[str] = None
    user_name: str = "anonymous"

    class Config:
        frozen = True


def create_customer_session(account_id: str, user_name: str = "customer") -> Session:
    """Factory for customer sessions — always requires an account_id."""
    if not account_id:
        raise ValueError("Customer session requires an account_id")
    return Session(role=Role.CUSTOMER, account_id=account_id, user_name=user_name)


def create_internal_session(user_name: str = "agent") -> Session:
    """Factory for internal/agent sessions — can access all accounts."""
    return Session(role=Role.INTERNAL, account_id=None, user_name=user_name)
