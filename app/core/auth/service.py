from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.principal import PrincipalType, get_principal_model
from app.core.security import verify_password
from app.modules.admins.models import Admin

router = APIRouter(prefix="/auth", tags=["Authentication"])

class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    principal_type: PrincipalType
    state: str = Field(min_length=32, max_length=256)

    code_challenge: str = Field(
        min_length=43,
        max_length=128,
    )

    code_challenge_method: str = "S256"

class AuthorizeRequest(BaseModel):
    code: str
    code_verifier: str


async def authenticate_principal(
    db: AsyncSession,
    principal_type: PrincipalType,
    email: str,
    password: str,
):
    model = get_principal_model(principal_type)

    result = await db.execute(
        select(model).where(
            model.email == email.strip().lower(),
            model.is_active.is_(True),
        )
    )

    identity = result.scalar_one_or_none()

    if not identity or not verify_password(
        password,
        identity.password,
    ):
        return None

    return identity





