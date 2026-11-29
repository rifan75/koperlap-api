from uuid import UUID
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Response,
    Request,
)
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.dependencies import get_db
from app.core.redis import get_redis
from app.config import settings

from app.core.principal import Principal
from app.core.dependencies import get_current_token
from app.core.session import revoke_session
from app.core.auth.service import authenticate_principal, LoginRequest, AuthorizeRequest
from app.core.auth.authorization import (
    authorize,
    refresh_authorization,
    create_authorization_code,
)

class AuthorizeRequest(BaseModel):
    code: str
    code_verifier: str

router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)


def set_refresh_cookie(
    response: Response,
    refresh_token: str,
):
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=True,
        samesite="None",
        path="/auth",
        max_age=(
            settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400
        ),
    )


def clear_refresh_cookie(response: Response):
    response.delete_cookie(
        key="refresh_token",
        path="/auth",
        httponly=True,
        secure=True,
        samesite="None",
    )

# =========================
# LOGIN / LOGOUT
# =========================

@router.post("/login")
async def login(
    data: LoginRequest,
    db: AsyncSession = Depends(get_db),
    redis=Depends(get_redis),
):
    # 1. Authenticate admin
    admin = await authenticate_principal(
        db,
        data.principal_type,
        data.email,
        data.password,
    )

    if not admin:
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password",
        )

    # 2. Check account status
    if not admin.is_active:
        raise HTTPException(
            status_code=403,
            detail="Account is inactive",
        )

    # 3. Construct principal
    principal = Principal(
        id=admin.id,
        type="admin",
    )

    # 4. Create authorization code
    try:
        code = await create_authorization_code(
            redis=redis,
            principal=principal,
            state=data.state,
            code_challenge=data.code_challenge,
            code_challenge_method=data.code_challenge_method,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        )

    return {
        "code": code,
        "state": data.state,
    }

@router.post("/logout")
async def logout(
    payload: dict = Depends(get_current_token),
    db: AsyncSession = Depends(get_db),
):
    session_id = UUID(payload["session_id"])

    await revoke_session(
        db=db,
        session_id=session_id,
    )

    await db.commit()

    return {
        "message": "Successfully logged out"
    }


# =========================
# AUTHORIZE
# =========================

@router.post("/authorize")
async def authorize_endpoint(
    data: AuthorizeRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
):

    result = await authorize(
        redis=redis,
        db=db,
        code=data.code,
        verifier=data.code_verifier,
    )

    # Store refresh token in HttpOnly cookie
    set_refresh_cookie(
        response,
        result["refresh_token"],
    )

    # Never return refresh token in JSON
    return {
        "access_token": result["access_token"],
        "token_type": result["token_type"],
        "expires_in": result["expires_in"],
        "user": result["user"],
    }


# =========================
# REFRESH
# =========================

@router.post("/refresh")
async def refresh_endpoint(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):

    refresh_token = request.cookies.get(
        "refresh_token"
    )

    if not refresh_token:
        raise HTTPException(
            status_code=401,
            detail="Refresh token missing",
        )

    result = await refresh_authorization(
        db=db,
        refresh_token=refresh_token,
    )

    # Rotate cookie
    set_refresh_cookie(
        response,
        result["refresh_token"],
    )

    # Return access token only
    return {
        "access_token": result["access_token"],
        "token_type": "bearer",
        "expires_in": result["expires_in"],
        "user": result["user"],
    }
