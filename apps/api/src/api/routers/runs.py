from threading import Thread

from fastapi import APIRouter, Depends, HTTPException
from indy_db import User
from indy_kf_utils import get_seaweedfs_client
from indy_kf_utils.seaweedfs import ScriptNotUploaded

from api.dependencies import get_current_user
from api.jobs import run_job, store
from api.schemas import RunStatusResponse, StartRunRequest, storage_username

router = APIRouter()


@router.post('/runs', status_code=202, response_model=RunStatusResponse)
def create_run(body: StartRunRequest, current_user: User = Depends(get_current_user)):
    try:
        source = get_seaweedfs_client().fetch_script(storage_username(current_user), body.project).decode('utf-8')
    except ScriptNotUploaded:
        raise HTTPException(status_code=404, detail='Uploaded script not found.') from None
    except UnicodeDecodeError:
        raise HTTPException(status_code=422, detail='Uploaded script must be UTF-8.') from None
    except Exception:
        raise HTTPException(status_code=503, detail='Script storage is unavailable.') from None
    job = store.create(current_user.id, body.project, body.build_and_push, body.upload_pipeline)
    inputs = {'source_script': source, 'build_and_push': body.build_and_push, 'upload_pipeline': body.upload_pipeline}
    Thread(target=run_job, args=(job['id'], inputs), daemon=True).start()
    return job


@router.get('/runs', response_model=list[RunStatusResponse])
def list_runs(current_user: User = Depends(get_current_user)):
    return store.list(current_user.id)


@router.get('/runs/{run_id}/status', response_model=RunStatusResponse)
def run_status(run_id: str, current_user: User = Depends(get_current_user)):
    job = store.get(current_user.id, run_id)
    if job is None:
        raise HTTPException(status_code=404, detail='Job not found.')
    return job
