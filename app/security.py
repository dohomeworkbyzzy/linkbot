from __future__ import annotations

from fastapi import Header, HTTPException, Query


def verify_optional_bearer_token(
    expected_token: str,
    authorization: str | None = Header(default=None),
    access_token: str | None = Query(default=None),
) -> None:
    if not expected_token:
        return
    bearer = f"Bearer {expected_token}"
    if authorization == bearer or access_token == expected_token:
        return
    raise HTTPException(status_code=401, detail="invalid access token")
