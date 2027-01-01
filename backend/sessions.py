from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import require_admin
from database import q
import session_tracker

router = APIRouter(tags=["Scan Sessions"])


class StartSessionPayload(BaseModel):
    camera: str = Field(default="lab", max_length=100)


class VerifyReportPayload(BaseModel):
    employee_id: str = Field(min_length=1, max_length=64)


@router.post("/scan-sessions/start")
def start_scan_session(payload: StartSessionPayload):
    return session_tracker.start_session(payload.camera or "lab")


@router.post("/scan-sessions/{session_id}/stop")
def stop_scan_session(session_id: str):
    result = session_tracker.stop_session(session_id)
    if result is None:
        raise HTTPException(404, f"Scan session '{session_id}' not found.")
    return result


@router.get("/scan-sessions")
def get_scan_sessions(date: str = "", camera: str = "", status: str = "", limit: int = 100):
    return session_tracker.list_sessions(date=date, camera=camera, status=status, limit=limit)


@router.get("/scan-sessions/{session_id}")
def get_scan_session(session_id: str):
    result = session_tracker.get_session_detail(session_id)
    if result is None:
        raise HTTPException(404, f"Scan session '{session_id}' not found.")
    return result


@router.delete("/scan-sessions/{session_id}", dependencies=[Depends(require_admin)])
def delete_scan_session(session_id: str):
    rows = q("SELECT session_id FROM scan_sessions WHERE session_id=?", (session_id,))
    if not rows:
        raise HTTPException(404, f"Scan session '{session_id}' not found.")
    q("DELETE FROM session_employee_reports WHERE session_id=?", (session_id,))
    q("DELETE FROM scan_sessions WHERE session_id=?", (session_id,))
    return {"success": True, "session_id": session_id}


@router.get("/scan-reports")
def get_scan_reports(
    search: str = "",
    date: str = "",
    status: str = "",
    session_id: str = "",
    camera: str = "",
    limit: int = 200,
):
    return session_tracker.list_reports(
        search=search,
        date=date,
        status=status,
        session_id=session_id,
        camera=camera,
        limit=limit,
    )


@router.post("/scan-reports/{report_id}/verify", dependencies=[Depends(require_admin)])
def verify_scan_report(report_id: int, payload: VerifyReportPayload):
    res = session_tracker.manual_verify_report(report_id, payload.employee_id)
    if "error" in res:
        raise HTTPException(res.get("code", 400), res["error"])
    return res
