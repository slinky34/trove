"""What Trove is doing right now: scans, downloads, imports (the Activity panel)."""

from __future__ import annotations

import datetime as dt
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove import activity
from trove.api.deps import current_user
from trove.db import get_session
from trove.models import Library, MediaRequest, ScanJob, ScanStatus, SourceFollow, User

router = APIRouter(tags=["activity"])


def _iso(value: dt.datetime | float | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return dt.datetime.fromtimestamp(value, dt.UTC).isoformat()
    return value.isoformat()


@router.post("/activity/{task_id}/cancel")
async def cancel_task(task_id: int, user: User = Depends(current_user)) -> dict[str, bool]:
    from fastapi import HTTPException

    if not user.is_admin:
        raise HTTPException(403, "Administrator access required")
    return {"cancelling": activity.cancel(task_id)}


@router.get("/activity")
async def get_activity(session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict[str, Any]:
    items: list[dict[str, Any]] = []

    scans = (await session.execute(
        select(ScanJob, Library.name)
        .join(Library, Library.id == ScanJob.library_id)
        .where(ScanJob.status.in_((ScanStatus.QUEUED, ScanStatus.RUNNING)))
        .order_by(ScanJob.id.desc())
    )).all()
    for job, name in scans:
        total = None
        if job.message and job.message.startswith("of "):
            try:
                total = int(job.message[3:])
            except ValueError:
                total = None
        from trove.scanner.service import CURRENT

        now_reading = CURRENT.get(job.library_id)
        items.append({
            "kind": "scan", "title": f"Scanning {name}",
            "detail": f"{job.files_seen} files checked" + (f" of {total}" if total else "")
            + (f" · now: {now_reading}" if now_reading else ""),
            "progress": [job.files_seen, total] if total else None,
            "state": getattr(job.status, "value", job.status),
            "started": _iso(job.started_at), "link": f"/library/{job.library_id}",
            "cancel": f"/libraries/{job.library_id}/scan/cancel" if user.is_admin else None,
        })

    follows = (await session.execute(
        select(SourceFollow).where(SourceFollow.state.in_(("queued", "downloading")))
    )).scalars().all()
    from trove.sources.manga import downloaded_count

    for f in follows:
        done = downloaded_count(f)
        items.append({
            "kind": "manga", "title": f.title,
            "detail": ("Waiting to download" if f.state == "queued" else "Downloading chapters")
            + (f" · {done}/{f.total_chapters}" if f.total_chapters else ""),
            "progress": [done, f.total_chapters] if f.total_chapters else None,
            "state": f.state, "started": _iso(f.updated_at),
            "link": f"/series/{f.series_id}" if f.series_id else "/requests?tab=manga",
            "cover": f.cover_url,
        })

    stmt = select(MediaRequest).where(MediaRequest.status == "processing")
    if not user.is_admin:
        stmt = stmt.where(MediaRequest.user_id == user.id)
    for r in (await session.execute(stmt.order_by(MediaRequest.updated_at.desc()).limit(50))).scalars():
        items.append({
            "kind": "request", "title": r.title,
            "detail": " · ".join(x for x in (r.kind, r.service, r.note) if x),
            "progress": None, "state": "processing", "started": _iso(r.updated_at),
            "link": "/requests", "cover": r.cover_url, "cancel": f"/requests/{r.id}/cancel",
        })

    snap = activity.snapshot()
    if user.is_admin:
        for e in snap["running"]:
            items.append({
                "kind": e["kind"], "title": e["title"], "detail": e.get("detail"),
                "progress": list(e["progress"]) if e.get("progress") else None,
                "state": "running", "started": _iso(e["started"]), "link": None,
                "cancel": f"/activity/{e['id']}/cancel" if e.get("cancellable") and not e.get("cancelled") else None,
            })
    recent = [
        {"kind": e["kind"], "title": e["title"], "detail": e.get("detail"), "ok": e.get("ok", True),
         "finished": _iso(e.get("finished"))}
        for e in (snap["recent"] if user.is_admin else [])
    ]
    if user.is_admin:
        done_scans = (await session.execute(
            select(ScanJob, Library.name).join(Library, Library.id == ScanJob.library_id)
            .where(ScanJob.status.in_((ScanStatus.SUCCEEDED, ScanStatus.FAILED)), ScanJob.finished_at.is_not(None))
            .order_by(ScanJob.finished_at.desc()).limit(5)
        )).all()
        for job, name in done_scans:
            recent.append({
                "kind": "scan", "title": f"Scanned {name}",
                "detail": f"+{job.items_added} new, {job.items_updated} updated, {job.items_removed} removed"
                + (f", {job.errors} errors" if job.errors else ""),
                "ok": job.status == ScanStatus.SUCCEEDED, "finished": _iso(job.finished_at),
            })
        recent.sort(key=lambda r: r["finished"] or "", reverse=True)
    return {"active": len(items), "items": items, "recent": recent[:12]}
