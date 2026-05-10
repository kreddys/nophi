from importlib.metadata import PackageNotFoundError, version

from fastapi import APIRouter, Depends
from pydantic.networks import EmailStr

from app.api.deps import get_current_active_superuser
from app.core.config import settings
from app.models import Message
from app.utils import generate_test_email, send_email

router = APIRouter(prefix="/utils", tags=["utils"])


@router.post(
    "/test-email/",
    dependencies=[Depends(get_current_active_superuser)],
    status_code=201,
)
def test_email(email_to: EmailStr) -> Message:
    """
    Test emails.
    """
    email_data = generate_test_email(email_to=email_to)
    send_email(
        email_to=email_to,
        subject=email_data.subject,
        html_content=email_data.html_content,
    )
    return Message(message="Test email sent")


@router.get("/health-check/")
async def health_check() -> bool:
    return True


@router.get("/version/")
def get_version() -> dict[str, str]:
    """Return the running NOPHI version and deployment mode.

    Open endpoint by design — clients (including the agent skill) call this
    before any authenticated request to surface compatibility info in bug
    reports without needing credentials.
    """
    try:
        app_version = version("app")
    except PackageNotFoundError:
        app_version = "unknown"
    return {
        "version": app_version,
        "mode": "local" if settings.LOCAL_MODE else "full-stack",
    }
