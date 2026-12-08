from fastapi import APIRouter, Depends, HTTPException
from indy_db import User

from api.dependencies import get_current_user
from api.schemas import StartRunRequest

router = APIRouter()


@router.post('/runs')
def create_run(body: StartRunRequest, current_user: User = Depends(get_current_user)):
    raise HTTPException(status_code=503, detail='Pipeline preparation is not yet available.')
