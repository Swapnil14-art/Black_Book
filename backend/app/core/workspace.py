from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User, UserRole

WORKSPACE_EMAIL = "workspace@local"


async def get_workspace_user(db: AsyncSession) -> User:
    """Return the single local workspace owner row required by FK constraints (no login auth)."""
    user = (
        await db.execute(select(User).where(User.email == WORKSPACE_EMAIL))
    ).scalar_one_or_none()
    if user is None:
        user = User(
            email=WORKSPACE_EMAIL,
            password_hash="disabled",
            full_name="Faculty Workspace",
            role=UserRole.FACULTY,
            is_active=True,
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
    return user
