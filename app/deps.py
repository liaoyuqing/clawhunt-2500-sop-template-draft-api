from __future__ import annotations

import uuid

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import unauthorized
from app.models import IamUser

STUB_HEADER = "X-Stub-User"


def current_user(request: Request, session: Session = Depends(get_db)) -> IamUser:
    """Resolve the caller from the S2-IAM stub header."""
    raw = request.headers.get(STUB_HEADER)
    if raw is None or raw.strip() == "":
        raise unauthorized()
    try:
        user_id = uuid.UUID(raw.strip())
    except ValueError as exc:
        raise unauthorized("MALFORMED_IDENTITY") from exc
    user = session.get(IamUser, user_id)
    if user is None:
        raise unauthorized("UNKNOWN_IDENTITY")
    return user

