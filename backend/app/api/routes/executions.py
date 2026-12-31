import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app.core.auth import AuthenticatedUser, authenticated_user_id, get_current_user
from app.database.supabase_http import SupabaseConflict
from app.options.executions import (
    CSVPreview, CSVPreviewInput, ExecutionCreate, ExecutionImport, ExecutionRead, XLSXPreviewInput,
    list_executions, preview_csv, preview_xlsx, save_execution, save_import,
)

router = APIRouter(prefix="/api/v1/manual-executions", tags=["Manual execution records"])
logger = logging.getLogger(__name__)


@router.post("/import/preview", response_model=CSVPreview)
async def import_preview(
    data: CSVPreviewInput, user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> CSVPreview:
    try:
        return await run_in_threadpool(preview_csv, data.csv_text)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post("/import/preview-xlsx", response_model=CSVPreview)
async def import_xlsx_preview(
    data: XLSXPreviewInput, user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> CSVPreview:
    try:
        return await run_in_threadpool(preview_xlsx, data.xlsx_base64)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post("/import", response_model=list[ExecutionRead], status_code=201)
async def import_executions(
    data: ExecutionImport, user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> list[ExecutionRead]:
    try:
        return await run_in_threadpool(save_import, authenticated_user_id(user), data)
    except (IntegrityError, SupabaseConflict) as error:
        logger.warning("Execution import conflicted with existing records.")
        raise HTTPException(status_code=409, detail="Import conflicts with existing records; nothing was saved.") from error
    except (SQLAlchemyError, RuntimeError) as error:
        logger.error("Could not import execution records (%s).", type(error).__name__)
        raise HTTPException(status_code=503, detail="Execution import could not be saved.") from error


@router.get("", response_model=list[ExecutionRead])
async def history(user: Annotated[AuthenticatedUser, Depends(get_current_user)]) -> list[ExecutionRead]:
    try:
        return await run_in_threadpool(list_executions, authenticated_user_id(user))
    except (SQLAlchemyError, RuntimeError) as error:
        logger.error("Could not retrieve execution records (%s).", type(error).__name__)
        raise HTTPException(status_code=503, detail="Execution records are unavailable.") from error


@router.post("", response_model=ExecutionRead, status_code=201)
async def create(
    data: ExecutionCreate, user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> ExecutionRead:
    try:
        return await run_in_threadpool(save_execution, authenticated_user_id(user), data)
    except (SQLAlchemyError, RuntimeError) as error:
        logger.error("Could not save an execution record (%s).", type(error).__name__)
        raise HTTPException(status_code=503, detail="Execution record could not be saved.") from error
