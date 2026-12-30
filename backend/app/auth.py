import hmac
import os

from fastapi import Header, HTTPException


def require_key(authorization: str = Header(default="")) -> None:
    expected = os.environ.get("GATEWAY_KEY", "")
    scheme, _, token = authorization.partition(" ")
    # An unset GATEWAY_KEY rejects everyone rather than letting everyone in.
    if not expected or scheme.lower() != "bearer" or not hmac.compare_digest(token.encode(), expected.encode()):
        raise HTTPException(401, "Missing or wrong gateway key")
