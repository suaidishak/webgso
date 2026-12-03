from fastapi import APIRouter, Depends, Request

from ..auth import require_admin
from ..models import AppUser

router = APIRouter(prefix="/mqtt", tags=["mqtt"])


@router.get("/readings")
async def readings(request: Request, _operator: AppUser = Depends(require_admin)):
    return request.app.state.bidor_mqtt.snapshot()
