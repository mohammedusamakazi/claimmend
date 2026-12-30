"""Shared API dependencies: database session, services and the signed-in user."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta

from fastapi import Depends, HTTPException, Request, status
from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.orm import Session

from claimmend.db import session_scope
from claimmend.models import User
from claimmend.services import Services, build_services

passwords = PasswordHash.recommended()


def get_db() -> Iterator[Session]:
    with session_scope() as session:
        yield session


def get_services(session: Session = Depends(get_db)) -> Services:
    return build_services(session)


def current_user(request: Request, session: Session = Depends(get_db)) -> User:
    user_id = request.session.get("user_id")
    user = session.get(User, user_id) if user_id else None
    if user is None or user.disabled or not _session_still_valid(request, user):
        request.session.clear()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "sign in first")
    return user


def _session_still_valid(request: Request, user: User) -> bool:
    if user.sessions_valid_after is None:
        return True
    issued = request.session.get("issued", 0)
    cutoff = user.sessions_valid_after
    cutoff = cutoff if cutoff.tzinfo else cutoff.replace(tzinfo=UTC)
    return float(issued) >= cutoff.timestamp()


ROLES = {"operator": 0, "billing": 1, "coder": 2, "owner": 3}


def require(role: str) -> Callable[..., User]:
    """Roles are ranked operator < billing < coder < owner; a higher role may do a lower one's work."""

    def check(user: User = Depends(current_user)) -> User:
        if ROLES.get(user.role, -1) < ROLES[role]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"needs the {role} role")
        return user

    return check


def authenticate(session: Session, username: str, password: str) -> User | None:
    user = session.execute(select(User).where(User.username == username)).scalar_one_or_none()
    if user is None or user.disabled or not passwords.verify(password, user.password_hash):
        return None
    return user


class LoginThrottle:
    """At most `limit` failed sign-ins per username in `window`, per process. Then wait."""

    def __init__(self, limit: int = 10, window: timedelta = timedelta(minutes=15)) -> None:
        self.limit, self.window = limit, window
        self._failures: dict[str, deque[datetime]] = defaultdict(deque)

    def _recent(self, username: str, now: datetime) -> deque[datetime]:
        failures = self._failures[username.lower()]
        while failures and now - failures[0] > self.window:
            failures.popleft()
        return failures

    def blocked(self, username: str, now: datetime) -> bool:
        return len(self._recent(username, now)) >= self.limit

    def failed(self, username: str, now: datetime) -> None:
        self._recent(username, now).append(now)

    def succeeded(self, username: str) -> None:
        self._failures.pop(username.lower(), None)


throttle = LoginThrottle()
