from fastapi import APIRouter, Query, Depends
from app.models.schemas import HistoryResponse, GenericSuccessResponse
from app.services.history_service import history_service
from app.core.auth_middleware import get_current_user
from app.core.security import verify_api_authorization

router = APIRouter(prefix="/api/history", tags=["Search History"])


@router.get("", response_model=HistoryResponse)
def get_history(
    limit: int = Query(default=50, ge=1, le=500),
    session: dict = Depends(get_current_user),
):
    """Returns recent user queries with result counts and timestamps."""
    return history_service.get_history(limit=limit, user_id=session["user_id"])


@router.delete("", response_model=GenericSuccessResponse, dependencies=[Depends(verify_api_authorization)])
def clear_history(session: dict = Depends(get_current_user)):
    """Clears all local search history entries for the authenticated user."""
    history_service.clear_history(user_id=session["user_id"])
    return GenericSuccessResponse(success=True, message="Search history cleared successfully")


@router.get("/failed", response_model=HistoryResponse)
def get_zero_result_queries(
    limit: int = Query(default=50, ge=1, le=500),
    session: dict = Depends(get_current_user),
):
    """
    Returns queries that yielded zero results as an insight for discoverability,
    distinct from technical system failures.
    """
    return history_service.get_zero_result_queries(limit=limit, user_id=session["user_id"])
