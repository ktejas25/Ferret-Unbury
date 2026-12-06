from typing import List
from fastapi import APIRouter, HTTPException, Path, Depends
from app.models.schemas import (
    IndexStatusResponse, FolderItem, AddFolderRequest,
    RebuildIndexRequest, GenericSuccessResponse
)
from app.services.index_service import index_service
from app.core.auth_middleware import get_current_user
from app.core.security import verify_api_authorization

router = APIRouter(prefix="/api/index", tags=["Index Management"])


@router.get("/status", response_model=IndexStatusResponse)
def get_index_status(session: dict = Depends(get_current_user)):
    """Returns database and vector index statistics, queue counts, and worker status."""
    return index_service.get_status(user_id=session["user_id"])


@router.get("/folders", response_model=List[FolderItem])
def list_folders(session: dict = Depends(get_current_user)):
    """Lists all monitored folders with scan status, file counts, and timestamps."""
    return index_service.list_folders(user_id=session["user_id"])


@router.post("/folders", response_model=FolderItem, dependencies=[Depends(verify_api_authorization)])
def add_folder(req: AddFolderRequest, session: dict = Depends(get_current_user)):
    """Registers a new folder for monitoring, validates path, and initiates initial scan."""
    success, msg, item = index_service.add_folder(req.path, user_id=session["user_id"])
    if not success:
        if "already monitored" in msg:
            raise HTTPException(status_code=409, detail=msg)
        raise HTTPException(status_code=400, detail=msg)
    return item


@router.delete("/folders/{folder_id}", response_model=GenericSuccessResponse, dependencies=[Depends(verify_api_authorization)])
def remove_folder(folder_id: int = Path(..., ge=1), session: dict = Depends(get_current_user)):
    """Removes a folder from monitoring and safely cleans up associated vectors."""
    success, msg = index_service.remove_folder(folder_id, user_id=session["user_id"])
    if not success:
        raise HTTPException(status_code=404, detail=msg)
    return GenericSuccessResponse(success=True, message=msg)


@router.post("/rebuild", response_model=GenericSuccessResponse, dependencies=[Depends(verify_api_authorization)])
def rebuild_index(req: RebuildIndexRequest, session: dict = Depends(get_current_user)):
    """Resets the vector index and database state to trigger a full re-indexing of all monitored files."""
    if not req.confirm:
        raise HTTPException(status_code=400, detail="Rebuild must be explicitly confirmed")
    success, msg = index_service.rebuild_index(user_id=session["user_id"])
    if not success:
        raise HTTPException(status_code=500, detail=msg)
    return GenericSuccessResponse(success=True, message=msg)


@router.post("/pause", response_model=GenericSuccessResponse, dependencies=[Depends(verify_api_authorization)])
def pause_worker():
    """Pauses background indexing workers without stopping search or API services."""
    success, msg = index_service.pause_worker()
    return GenericSuccessResponse(success=success, message=msg)


@router.post("/resume", response_model=GenericSuccessResponse, dependencies=[Depends(verify_api_authorization)])
def resume_worker():
    """Resumes paused background indexing workers."""
    success, msg = index_service.resume_worker()
    return GenericSuccessResponse(success=success, message=msg)
