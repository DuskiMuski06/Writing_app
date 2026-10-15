"""Backups of every world (storage/backups.py), for the Data and backups dialog.

Plain functions, so FastAPI runs them in its threadpool: listing reads each zip's
manifest, and nothing here may hold up the event loop. A backup itself runs on its
own thread; POST answers at once with the job, which the dialog follows.
"""

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from app.storage import backups

router = APIRouter(prefix="/api/backups")


def _fail(error: backups.BackupError):
    raise HTTPException(status_code=error.status, detail=str(error))


def _location() -> dict:
    location = backups.second_location()
    if not location:
        return {"path": "", "problem": ""}
    _, problem = backups.check_location(str(location))
    return {"path": str(location), "problem": problem}


@router.get("")
def list_backups():
    return JSONResponse({
        "backups": backups.list_backups(),
        "jobs": backups.active_jobs(),
        "automatic": {**backups.auto_state, "latest": backups.latest_automatic(), "every_hours": backups.AUTO_EVERY // 3600},
        "second_location": _location(),
        "folder": str(backups.backups_dir()),
    })


@router.post("", status_code=202)
def back_up_now(payload: dict = Body(default={})):
    label = payload.get("label", "") if isinstance(payload, dict) else ""
    if not isinstance(label, str):
        raise HTTPException(status_code=422, detail={"errors": {"label": "A label is text."}})
    job, joined = backups.start("manual", label)
    return {"job": job.public(), "joined": joined}


@router.get("/jobs/{job_id}")
def job_state(job_id: str):
    job = backups.job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="No such backup job.")
    return job.public()


@router.put("/settings")
def save_settings(payload: dict = Body(...)):
    raw = payload.get("second_location", "")
    if not isinstance(raw, str):
        raise HTTPException(status_code=422, detail={"errors": {"second_location": "Give a folder path."}})
    try:
        backups.set_location(raw)
    except backups.BackupError as error:
        raise HTTPException(status_code=422, detail={"errors": {"second_location": str(error)}})
    return {"second_location": _location()}


@router.get("/{name}/download")
def download(name: str):
    try:
        path = backups.backup_path(name)
    except backups.BackupError as error:
        _fail(error)
    return FileResponse(path, media_type="application/zip", filename=name)


@router.post("/{name}/verify")
def verify(name: str):
    try:
        return backups.verify(name)
    except backups.BackupError as error:
        _fail(error)


@router.delete("/{name}", status_code=204)
def delete(name: str):
    try:
        backups.delete(name)
    except backups.BackupError as error:
        _fail(error)
