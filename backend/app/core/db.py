from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine, select

from app import crud
from app.core.config import settings
from app.models import User, UserCreate


def _make_engine() -> "Engine":
    url = settings.SQLALCHEMY_DATABASE_URI
    if settings.LOCAL_MODE:
        # SQLite needs check_same_thread=False for multi-threaded FastAPI use.
        # create_all() replaces Alembic migrations — all models are already
        # imported above via app.models, so metadata is fully populated.
        engine = create_engine(url, connect_args={"check_same_thread": False})
        SQLModel.metadata.create_all(engine)
        return engine
    return create_engine(url)


engine = _make_engine()


def init_db(session: Session) -> None:
    if not settings.FIRST_SUPERUSER or not settings.FIRST_SUPERUSER_PASSWORD:
        return

    user = session.exec(
        select(User).where(User.email == settings.FIRST_SUPERUSER)
    ).first()
    if not user:
        user_in = UserCreate(
            email=settings.FIRST_SUPERUSER,
            password=settings.FIRST_SUPERUSER_PASSWORD,
            is_superuser=True,
        )
        user = crud.create_user(session=session, user_create=user_in)
