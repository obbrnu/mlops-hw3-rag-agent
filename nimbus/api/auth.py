import os
from secrets import compare_digest
from fastapi import Depends, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer


bearer = HTTPBearer(auto_error=False)

users = {
    os.environ["TOKEN_ALICE"]: "alice",
    os.environ["TOKEN_ANTON"]: "anton",
    os.environ["TOKEN_OLGA"]: "olga",
    os.environ["TOKEN_BORIS"]: "boris",
}

if "" in users or len(users) != 4:
    raise ValueError("User tokens must be non-empty and unique")


def get_user_id(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> str:
    if credentials is None or credentials.credentials not in users:
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return users[credentials.credentials]


def require_write_key(x_write_key: str = Header(default="")):
    expected_key = os.environ["DOMAIN_WRITE_KEY"]

    if not x_write_key or not compare_digest(x_write_key.encode(), expected_key.encode()):
        raise HTTPException(status_code=403, detail="Invalid write key")