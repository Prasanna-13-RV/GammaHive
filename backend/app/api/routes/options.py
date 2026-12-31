from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException

from app.core.auth import get_current_user
from app.options.analytics import ManualOptionInput, OptionAnalytics, OptionDataError, calculate_option

router = APIRouter(
    prefix="/api/v1/options",
    tags=["Manual options research"],
    dependencies=[Depends(get_current_user)],
)


@router.post("/manual/analytics", response_model=OptionAnalytics)
async def manual_analytics(
    data: ManualOptionInput,
) -> OptionAnalytics:
    try:
        return calculate_option(data, datetime.now(timezone.utc))
    except OptionDataError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
