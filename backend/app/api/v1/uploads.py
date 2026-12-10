"""CSV uploads. See app/services/uploads.py for the rules.

GET  /uploads/templates/{kind}        CSV template (header + 2 example rows from the current data); any user
POST /uploads/{kind}                  multipart `file` -> validation report (nothing applied); upload:manage
POST /uploads/{upload_id}/apply       apply a VALIDATED upload with zero errors; upload:manage
GET  /uploads                         history (newest first); upload:manage or audit:read
GET  /uploads/{upload_id}             full report incl. per-row errors / warnings; upload:manage or audit:read
GET  /uploads/evaluation              error-injection evaluation of the validator; upload:manage or audit:read
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Path, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import http_error
from app.core.rbac import facility_scope, get_current_user, has_permission, require_permission
from app.db.models import UploadBatch, User
from app.db.session import get_db
from app.services import uploads as svc

router = APIRouter(prefix="/uploads", tags=["uploads"])

KIND_PATTERN = "^(" + "|".join(svc.KINDS) + ")$"


def _reader(user: User = Depends(get_current_user)) -> User:
    if not (has_permission(user, "upload:manage") or has_permission(user, "audit:read")):
        raise HTTPException(403, "Missing permission: upload:manage or audit:read")
    return user


@router.get("/templates/{kind}")
def template(kind: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Response:
    """A CSV template for an upload kind, with example rows from the caller's scope (404 for an unknown kind)."""
    try:
        text = svc.template_csv(db, kind, facility_scope(user))
    except svc.UploadError as exc:
        raise http_error(exc) from exc
    return Response(content=text, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="medrelay_{kind}_template.csv"'})


@router.get("")
def history(limit: int = Query(50, ge=1, le=500), kind: str | None = Query(None, pattern=KIND_PATTERN),
            _user: User = Depends(_reader), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """Recent uploads, newest first (perm upload:manage or audit:read)."""
    return svc.uploads_history(db, limit=limit, kind=kind)


@router.get("/evaluation")
def evaluation(per_rule: int = Query(20, ge=1, le=100), clean_rows: int = Query(200, ge=10, le=1000),
               _user: User = Depends(_reader), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Error-injection evaluation of the validator on the current data (read-only, deterministic)."""
    return svc.evaluate_validator(db, per_rule=per_rule, clean_rows=clean_rows)


@router.get("/{upload_id}")
def detail(upload_id: int = Path(..., ge=1, le=2**63 - 1), _user: User = Depends(_reader),
           db: Session = Depends(get_db)) -> dict[str, Any]:
    """One upload with its full validation report (perm upload:manage or audit:read; 404 if unknown)."""
    ub = db.get(UploadBatch, upload_id)
    if ub is None:
        raise HTTPException(404, f"Unknown upload {upload_id}")
    names = dict(db.execute(select(User.id, User.name).where(User.id == ub.uploaded_by)).all()) if ub.uploaded_by else {}
    return svc.upload_out(ub, names, full=True)


@router.post("/{kind}")
def upload(kind: str, file: UploadFile = File(...), user: User = Depends(require_permission("upload:manage")),
           db: Session = Depends(get_db)) -> dict[str, Any]:
    """Upload a CSV and get its dry-run validation report (perm upload:manage; 404 unknown kind, 413 too large)."""
    if kind not in svc.KINDS:
        raise HTTPException(404, f"Unknown upload kind '{kind}' (expected {', '.join(svc.KINDS)})")
    content = file.file.read(svc.MAX_BYTES + 1)
    try:
        ub = svc.create_upload(db, kind, file.filename, content, user, facility_scope(user))
    except svc.UploadError as exc:
        raise http_error(exc) from exc
    db.commit()
    return svc.upload_out(ub, {user.id: user.name}, full=True)


@router.post("/{upload_id}/apply")
def apply(upload_id: int = Path(..., ge=1, le=2**63 - 1), recompute: bool = False,
          user: User = Depends(require_permission("upload:manage")), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Apply a validated upload, optionally rerunning the engines (perm upload:manage; 404 or 409 on refusal)."""
    try:
        applied = svc.apply_upload(db, upload_id, user, facility_scope(user))
    except svc.UploadError as exc:
        raise http_error(exc) from exc
    ub = db.get(UploadBatch, upload_id)
    if ub is None:  # apply_upload already raised 404 for an unknown id; this only narrows the type
        raise HTTPException(404, f"Unknown upload {upload_id}")
    out: dict[str, Any] = {"upload": svc.upload_out(ub, {user.id: user.name}),
                           "applied": applied, "run": None}
    if recompute and has_permission(user, "engine:recompute"):
        from app.engines.pipeline import run_pipeline

        run = run_pipeline(db, trigger="upload")
        out["run"] = {"id": run.id, "status": run.status, "duration_ms": run.duration_ms}
    return out
