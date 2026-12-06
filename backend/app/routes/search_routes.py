from fastapi import APIRouter, HTTPException, Query, Depends
from app.models.schemas import SearchRequest, SearchResponse, OpenFileRequest, SearchSuggestionResponse, GenericSuccessResponse
from app.core.auth_middleware import get_current_user
from app.services.search_service import search_service

router = APIRouter(prefix="/api/search", tags=["Search"])


@router.post("", response_model=SearchResponse)
def perform_search(request: SearchRequest, session: dict = Depends(get_current_user)):
    """
    Searches indexed files using natural-language semantic query,
    falling back to filename and metadata matching if semantic results are empty.
    """
    if not request.query.strip():
        raise HTTPException(status_code=400, detail="Search query cannot be empty")
    return search_service.search(request, user_id=session["user_id"])


@router.post("/open", response_model=GenericSuccessResponse)
def open_file(request: OpenFileRequest, session: dict = Depends(get_current_user)):
    """
    Safely opens a selected file or its containing folder with the OS default application
    after verifying that the path resides within an actively monitored root.
    """
    success, msg = search_service.open_file(
        file_id=request.file_id,
        path=request.path,
        open_folder=request.open_containing_folder,
        user_id=session["user_id"],
    )
    if not success:
        if "Access denied" in msg:
            raise HTTPException(status_code=403, detail=msg)
        raise HTTPException(status_code=404, detail=msg)
    return GenericSuccessResponse(success=True, message=msg)


@router.get("/suggest", response_model=SearchSuggestionResponse)
def get_suggestions(
    q: str = Query(..., min_length=1, max_length=100),
    session: dict = Depends(get_current_user),
):
    """Returns autocomplete suggestions from recent queries and indexed filenames."""
    suggestions = search_service.get_suggestions(q, user_id=session["user_id"])
    return SearchSuggestionResponse(query=q, suggestions=suggestions)
