from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from jose import jwt, JWTError

from app.database import AsyncSessionLocal
from app.models import User
from app.core.security import SECRET_KEY, ALGORITHM
from app.services.ai_client import AIClient

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


async def get_db():
    """Dostarcza sesję bazy danych jako zależność FastAPI."""
    async with AsyncSessionLocal() as session:
        yield session


def get_ai_client() -> AIClient:
    """Dostarcza klienta AI skonfigurowanego dla aplikacji."""
    try:
        return AIClient.from_settings()
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Usługa generowania AI nie jest poprawnie skonfigurowana.",
        ) from None


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Dekoduje token JWT i zwraca obiekt zalogowanego użytkownika."""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id: str = payload.get("sub")
        if user_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Brak ID w tokenie.",
            )
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Nieprawidłowy lub wygasły token.",
        )

    result = await db.execute(select(User).where(User.id == int(user_id)))
    user = result.scalars().first()

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Użytkownik nie istnieje.",
        )
    return user
