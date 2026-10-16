"""Backups of every world (storage/backups.py), for the Data and backups dialog.

Plain functions, so FastAPI runs them in its threadpool: listing reads each zip's
manifest, and nothing here may hold up the event loop. A backup itself runs on its
own thread; POST answers at once with the job, which the dialog follows.
"""

from fastapi import APIRouter, Body, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from app.storage import backups, history, restore
from app.storage.worlds import NotFound

router = APIRouter(prefix="/api/backups")
recover_router = APIRouter()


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
        "history": history.failures(),  # earlier versions that couldn't be kept since the app started (B4)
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


@router.post("/upload")
def upload(file: UploadFile = File(...)):
    """A zip downloaded earlier (or from another computer), checked as untrusted."""
    try:
        name = restore.save_upload(file.file, file.filename or "")
        return {"name": name, "contents": restore.contents(name)}
    except restore.RestoreError as error:
        raise HTTPException(status_code=error.status, detail={"errors": {"file": str(error)}})


@router.get("/restore-jobs/{job_id}")
def restore_job(job_id: str):
    job = restore.job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="No such restore.")
    return job.public()


@router.get("/{name}/contents")
def contents(name: str):
    try:
        return restore.contents(name)
    except restore.RestoreError as error:
        raise HTTPException(status_code=error.status, detail=str(error))


@router.post("/{name}/restore", status_code=202)
def start_restore(name: str, payload: dict = Body(...)):
    raw = payload.get("choices") if isinstance(payload, dict) else None
    if not isinstance(raw, list) or not all(isinstance(c, dict) for c in raw):
        raise HTTPException(status_code=422, detail="Send the worlds to restore as choices.")
    choices = [restore.Choice(world=str(c.get("world", "")), mode=str(c.get("mode", "new")), confirm=str(c.get("confirm", "")))
               for c in raw]
    try:
        # The quick checks (names typed, worlds present) answer now; the rest runs in the background.
        source = restore.open_source(name)
        try:
            restore.check_choices(source, choices)
        finally:
            source.close()
    except restore.RestoreError as error:
        raise HTTPException(status_code=error.status, detail=str(error))
    return {"job": restore.start(name, choices).public()}


@router.get("/{name}/worlds/{world_id}/items")
def items(name: str, world_id: str, target: str = Query(...)):
    try:
        return {"items": restore.items(name, world_id, target)}
    except restore.RestoreError as error:
        raise HTTPException(status_code=error.status, detail=str(error))


@router.get("/{name}/worlds/{world_id}/items/{kind}/{item_id}")
def item(name: str, world_id: str, kind: str, item_id: str):
    try:
        return restore.item(name, world_id, kind, item_id)
    except restore.RestoreError as error:
        raise HTTPException(status_code=error.status, detail=str(error))


@recover_router.post("/api/worlds/{world_id}/recover")
def recover(world_id: str, payload: dict = Body(...)):
    try:
        return restore.recover(str(payload.get("source", "")), str(payload.get("world", "")), str(payload.get("kind", "")),
                               str(payload.get("id", "")), world_id, str(payload.get("mode", "copy")))
    except restore.RestoreError as error:
        raise HTTPException(status_code=error.status, detail=str(error))
    except NotFound as error:
        raise HTTPException(status_code=404, detail=str(error))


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
