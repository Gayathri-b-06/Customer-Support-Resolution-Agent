"""Login, logout, and current-user endpoints."""

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_current_user, get_db_session
from app.api.errors import ApiError, openapi_error_responses
from app.config import Settings
from app.db.models.models import User
from app.schemas.auth import AuthUserResponse, LoginRequest
from app.services.auth_service import AUTH_COOKIE_NAME, authenticate_user, create_access_token


def build_auth_router() -> APIRouter:
    router = APIRouter(prefix="/auth", tags=["auth"])

    @router.post(
        "/login",
        operation_id="login",
        response_model=AuthUserResponse,
        responses=openapi_error_responses(401, 422, 500),
    )
    def login(
        body: LoginRequest,
        response: Response,
        session: Session = Depends(get_db_session),
        settings: Settings = Depends(get_app_settings),
    ) -> AuthUserResponse:
        user = authenticate_user(session, body.email, body.password)
        if user is None:
            raise ApiError(
                status.HTTP_401_UNAUTHORIZED,
                "INVALID_CREDENTIALS",
                "Invalid email or password",
            )
        token = create_access_token(user.id, settings)
        response.set_cookie(
            key=AUTH_COOKIE_NAME,
            value=token,
            max_age=settings.jwt_expiry_minutes * 60,
            path="/",
            httponly=True,
            secure=settings.auth_cookie_secure,
            samesite="lax",
        )
        return _user_response(user)

    @router.post(
        "/logout",
        operation_id="logout",
        status_code=status.HTTP_204_NO_CONTENT,
        responses=openapi_error_responses(500),
    )
    def logout(
        response: Response, settings: Settings = Depends(get_app_settings)
    ) -> Response:
        response.delete_cookie(
            key=AUTH_COOKIE_NAME,
            path="/",
            httponly=True,
            secure=settings.auth_cookie_secure,
            samesite="lax",
        )
        response.status_code = status.HTTP_204_NO_CONTENT
        return response

    @router.get(
        "/me",
        operation_id="me",
        response_model=AuthUserResponse,
        responses=openapi_error_responses(401, 422, 500),
    )
    def me(user: User = Depends(get_current_user)) -> AuthUserResponse:
        return _user_response(user)

    return router


def _user_response(user: User) -> AuthUserResponse:
    return AuthUserResponse(id=user.id, display_name=user.display_name, role=user.role)  # type: ignore[arg-type]
