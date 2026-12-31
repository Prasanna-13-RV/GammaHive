import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app.core.auth import AuthenticatedUser, authenticated_user_id, get_current_user
from app.risk.workflow import (
    ProposalCancelled, ProposalCreate, ProposalNotFound, ProposalRead, RiskSettingsInput,
    RiskSettingsRead, cancel_proposal, create_proposal, evaluate_proposal, list_proposals,
    read_settings, save_settings,
)

router = APIRouter(prefix="/api/v1/trading", tags=["Draft proposals"], dependencies=[Depends(get_current_user)])
logger = logging.getLogger(__name__)


@router.get("/risk-settings", response_model=RiskSettingsRead | None)
async def settings(user: Annotated[AuthenticatedUser, Depends(get_current_user)]) -> RiskSettingsRead | None:
    try:
        return await run_in_threadpool(read_settings, authenticated_user_id(user))
    except (SQLAlchemyError, RuntimeError) as error:
        logger.error("Could not retrieve risk settings (%s).", type(error).__name__)
        raise HTTPException(status_code=503, detail="Risk settings are unavailable.") from error


@router.put("/risk-settings", response_model=RiskSettingsRead)
async def update_settings(
    data: RiskSettingsInput, user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> RiskSettingsRead:
    try:
        return await run_in_threadpool(save_settings, authenticated_user_id(user), data)
    except (SQLAlchemyError, RuntimeError) as error:
        logger.error("Could not save risk settings (%s).", type(error).__name__)
        raise HTTPException(status_code=503, detail="Risk settings could not be saved.") from error


@router.get("/proposals", response_model=list[ProposalRead])
async def history(user: Annotated[AuthenticatedUser, Depends(get_current_user)]) -> list[ProposalRead]:
    try:
        return await run_in_threadpool(list_proposals, authenticated_user_id(user))
    except (SQLAlchemyError, RuntimeError) as error:
        logger.error("Could not retrieve proposal drafts (%s).", type(error).__name__)
        raise HTTPException(status_code=503, detail="Proposal drafts are unavailable.") from error


@router.post("/proposals", response_model=ProposalRead, status_code=201)
async def create(
    data: ProposalCreate, user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> ProposalRead:
    try:
        return await run_in_threadpool(create_proposal, authenticated_user_id(user), data)
    except (SQLAlchemyError, RuntimeError) as error:
        logger.error("Could not save proposal draft (%s).", type(error).__name__)
        raise HTTPException(status_code=503, detail="Proposal draft could not be saved.") from error


@router.post("/proposals/{proposal_id}/evaluate", response_model=ProposalRead)
async def evaluate(
    proposal_id: UUID, user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> ProposalRead:
    try:
        return await run_in_threadpool(evaluate_proposal, authenticated_user_id(user), proposal_id)
    except ProposalNotFound as error:
        raise HTTPException(status_code=404, detail="Proposal not found.") from error
    except ProposalCancelled as error:
        raise HTTPException(status_code=409, detail="Cancelled proposals cannot be evaluated.") from error
    except (SQLAlchemyError, RuntimeError) as error:
        logger.error("Could not evaluate proposal draft (%s).", type(error).__name__)
        raise HTTPException(status_code=503, detail="Proposal could not be evaluated.") from error


@router.post("/proposals/{proposal_id}/cancel", response_model=ProposalRead)
async def cancel(
    proposal_id: UUID, user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> ProposalRead:
    try:
        return await run_in_threadpool(cancel_proposal, authenticated_user_id(user), proposal_id)
    except ProposalNotFound as error:
        raise HTTPException(status_code=404, detail="Proposal not found.") from error
    except (SQLAlchemyError, RuntimeError) as error:
        logger.error("Could not cancel proposal draft (%s).", type(error).__name__)
        raise HTTPException(status_code=503, detail="Proposal could not be cancelled.") from error
