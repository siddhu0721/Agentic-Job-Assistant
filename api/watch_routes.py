from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response

from api.auth_routes import require_trusted_origin
from api.dependencies import UserStorageDep
from monitoring_store import MonitoringStore
from schemas import ScheduledWatch, WatchSettings

router = APIRouter(prefix="/watches", tags=["Watches"])
origin_guard = [Depends(require_trusted_origin)]


@router.get("", response_model=list[ScheduledWatch])
def list_watches(storage: UserStorageDep):
    return MonitoringStore(storage.monitoring_db).list_watches()


@router.post("", status_code=201, response_model=ScheduledWatch, dependencies=origin_guard)
def create_watch(settings: WatchSettings, storage: UserStorageDep):
    watch = ScheduledWatch(watch_id=str(uuid4()), **settings.model_dump())
    return MonitoringStore(storage.monitoring_db).save_watch(watch)


@router.put("/{watch_id}", response_model=ScheduledWatch, dependencies=origin_guard)
def update_watch(watch_id: str, settings: WatchSettings, storage: UserStorageDep):
    watch = MonitoringStore(storage.monitoring_db).update_watch(watch_id, settings)
    if watch is None:
        raise HTTPException(status_code=404, detail="Watch not found")
    return watch


@router.delete("/{watch_id}", status_code=204, dependencies=origin_guard)
def delete_watch(watch_id: str, storage: UserStorageDep):
    if not MonitoringStore(storage.monitoring_db).delete_watch(watch_id):
        raise HTTPException(status_code=404, detail="Watch not found")
    return Response(status_code=204)
