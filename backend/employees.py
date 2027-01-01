import json
import uuid
import cv2
import numpy as np
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from alerts import now
from auth import (
    COOKIE_NAME,
    SESSION_HOURS,
    create_admin_session,
    extract_token,
    is_admin_configured,
    is_request_authenticated,
    require_admin,
    revoke_admin_session,
    set_admin_password,
    verify_admin_password,
)
from database import q
import face_engine

auth_router = APIRouter(prefix="/auth/admin", tags=["Admin Auth"])
emp_router = APIRouter(prefix="/employees", tags=["Employees"])
id_router = APIRouter(tags=["Identification"])


# ---------------- Admin Auth ----------------

class PasswordPayload(BaseModel):
    password: str = Field(min_length=6, max_length=128)


class LoginPayload(BaseModel):
    password: str = Field(min_length=1, max_length=128)


@auth_router.get("/status")
def admin_status(request: Request):
    return {
        "configured": is_admin_configured(),
        "authenticated": is_request_authenticated(request),
    }


@auth_router.post("/setup")
def admin_setup(payload: PasswordPayload, response: Response):
    if is_admin_configured():
        raise HTTPException(409, "Administrator password is already configured. Please log in.")
    set_admin_password(payload.password)
    token = create_admin_session()
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=SESSION_HOURS * 3600,
    )
    return {"success": True, "authenticated": True, "token": token}


@auth_router.post("/login")
def admin_login(payload: LoginPayload, response: Response):
    if not is_admin_configured():
        raise HTTPException(403, "Administrator account is not configured yet. Complete setup first.")
    if not verify_admin_password(payload.password):
        raise HTTPException(401, "Invalid administrator password.")
    token = create_admin_session()
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=SESSION_HOURS * 3600,
    )
    return {"success": True, "authenticated": True, "token": token}


@auth_router.post("/logout")
def admin_logout(request: Request, response: Response):
    revoke_admin_session(extract_token(request))
    response.delete_cookie(COOKIE_NAME)
    return {"success": True, "authenticated": False}


# ---------------- Helpers ----------------

def _decode_image(data: bytes) -> np.ndarray:
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise HTTPException(400, "Uploaded file is not a valid readable image (use JPG or PNG).")
    return img


def _save_protected_photo(img: np.ndarray, face_box=None) -> str:
    face_engine.PROTECTED_PHOTOS_DIR.mkdir(parents=True, exist_ok=True)
    save_img = img
    if face_box and len(face_box) == 4:
        h, w = img.shape[:2]
        x1, y1, x2, y2 = face_box
        bw, bh = x2 - x1, y2 - y1
        cx1 = max(0, int(x1 - bw * 0.55))
        cy1 = max(0, int(y1 - bh * 0.55))
        cx2 = min(w, int(x2 + bw * 0.55))
        cy2 = min(h, int(y2 + bh * 0.70))
        if cx2 - cx1 >= 80 and cy2 - cy1 >= 80:
            save_img = img[cy1:cy2, cx1:cx2]
    filename = f"emp_{uuid.uuid4().hex}.jpg"
    cv2.imwrite(str(face_engine.PROTECTED_PHOTOS_DIR / filename), save_img)
    return filename


def _remove_protected_photo(filename: str | None):
    if not filename:
        return
    path = face_engine.PROTECTED_PHOTOS_DIR / filename
    try:
        if path.exists():
            path.unlink()
    except Exception:
        pass


def _employee_row_public(r: dict) -> dict:
    """Serialize employee metadata WITHOUT any biometric template bytes."""
    return {
        "employee_id": r["employee_id"],
        "full_name": r["full_name"],
        "job_role": r["job_role"] or "Unknown",
        "department": r["department"] or "Unknown",
        "contact_number": r.get("contact_number") or "",
        "email": r.get("email") or "",
        "assigned_work_area": r.get("assigned_work_area") or "",
        "assigned_camera": r.get("assigned_camera") or "",
        "shift_timing": r.get("shift_timing") or "",
        "status": r.get("status") or "active",
        "consent_status": r.get("consent_status") or "pending",
        "consent_timestamp": r.get("consent_timestamp"),
        "consent_withdrawn_at": r.get("consent_withdrawn_at"),
        "has_photo": bool(r.get("photo_filename")),
        "has_face_template": bool(r.get("tpl_id")),
        "face_quality_score": r.get("face_quality_score"),
        "template_model": r.get("model_name") if r.get("tpl_id") else None,
        "template_updated_at": r.get("tpl_updated_at") if r.get("tpl_id") else None,
        "created_at": r.get("created_at"),
        "updated_at": r.get("updated_at"),
    }


def _get_employee_full(employee_id: str) -> dict:
    rows = q(
        """SELECT e.*,
                  t.id AS tpl_id,
                  t.model_name,
                  t.face_quality_score,
                  t.updated_at AS tpl_updated_at
           FROM employees e
           LEFT JOIN employee_face_templates t ON t.employee_id = e.employee_id
           WHERE e.employee_id = ?""",
        (employee_id,),
    )
    if not rows:
        raise HTTPException(404, f"Employee '{employee_id}' not found.")
    return rows[0]


# ---------------- Engine Status & Settings ----------------

@emp_router.get("/engine-status")
def get_engine_status():
    return face_engine.engine_status()


class ThresholdPayload(BaseModel):
    threshold: float = Field(ge=0.25, le=0.80)


@emp_router.put("/settings/threshold", dependencies=[Depends(require_admin)])
def set_threshold(payload: ThresholdPayload):
    ts = now()
    val = f"{round(float(payload.threshold), 3)}"
    existing = q("SELECT key FROM app_settings WHERE key='face_match_threshold'")
    if existing:
        q("UPDATE app_settings SET value=?, updated_at=? WHERE key='face_match_threshold'", (val, ts))
    else:
        q("INSERT INTO app_settings(key, value, updated_at) VALUES('face_match_threshold', ?, ?)", (val, ts))
    return {"success": True, "threshold": float(val)}


# ---------------- Employee Directory (non-sensitive work fields) ----------------

@emp_router.get("/directory")
def employee_directory():
    rows = q(
        """SELECT employee_id, full_name, job_role, department, status,
                  assigned_work_area, assigned_camera, consent_status
           FROM employees
           WHERE status = 'active'
           ORDER BY full_name ASC, employee_id ASC"""
    )
    return rows


# ---------------- Admin Employee CRUD ----------------

@emp_router.get("", dependencies=[Depends(require_admin)])
def list_employees():
    rows = q(
        """SELECT e.*,
                  t.id AS tpl_id,
                  t.model_name,
                  t.face_quality_score,
                  t.updated_at AS tpl_updated_at
           FROM employees e
           LEFT JOIN employee_face_templates t ON t.employee_id = e.employee_id
           ORDER BY e.updated_at DESC, e.employee_id ASC"""
    )
    return [_employee_row_public(r) for r in rows]


@emp_router.post("", dependencies=[Depends(require_admin)])
def register_employee(
    employee_id: str = Form(...),
    full_name: str = Form(...),
    job_role: str = Form("Worker"),
    department: str = Form(""),
    contact_number: str = Form(""),
    email: str = Form(""),
    assigned_work_area: str = Form(""),
    assigned_camera: str = Form(""),
    shift_timing: str = Form(""),
    status: str = Form("active"),
    consent_granted: bool = Form(False),
    photo: UploadFile | None = File(None),
):
    emp_id = employee_id.strip().upper()
    name = full_name.strip()
    if not emp_id:
        raise HTTPException(400, "Employee ID is required.")
    if not name:
        raise HTTPException(400, "Full name is required.")

    if q("SELECT employee_id FROM employees WHERE employee_id=?", (emp_id,)):
        raise HTTPException(409, f"Employee ID '{emp_id}' is already registered.")

    ts = now()
    photo_filename = None
    tpl_data = None
    consent_status = "granted" if consent_granted else "pending"
    consent_ts = ts if consent_granted else None

    if photo is not None and photo.filename:
        if not consent_granted:
            raise HTTPException(
                400,
                "Explicit employee consent is required before processing and storing a facial reference template.",
            )
        img = _decode_image(photo.file.read())
        try:
            tpl_data = face_engine.extract_registration_template(img)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        except RuntimeError as exc:
            raise HTTPException(503, str(exc))

        photo_filename = _save_protected_photo(img, tpl_data["face_box"])

    q(
        """INSERT INTO employees(
            employee_id, full_name, photo_filename, job_role, department,
            contact_number, email, assigned_work_area, assigned_camera,
            shift_timing, status, consent_status, consent_timestamp,
            consent_text_version, created_at, updated_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            emp_id,
            name,
            photo_filename,
            job_role.strip() or "Unknown",
            department.strip() or "Unknown",
            contact_number.strip(),
            email.strip(),
            assigned_work_area.strip(),
            assigned_camera.strip(),
            shift_timing.strip(),
            status.strip() or "active",
            consent_status,
            consent_ts,
            "v1",
            ts,
            ts,
        ),
    )

    if tpl_data is not None:
        encrypted = face_engine.encrypt_embedding(tpl_data["embedding"])
        q(
            """INSERT INTO employee_face_templates(
                employee_id, model_name, encrypted_embedding, face_quality_score,
                created_at, updated_at
            ) VALUES(?,?,?,?,?,?)""",
            (
                emp_id,
                tpl_data["model_name"],
                encrypted,
                tpl_data["quality_score"],
                ts,
                ts,
            ),
        )
        face_engine.invalidate_template_cache()

    row = _get_employee_full(emp_id)
    return {
        "success": True,
        "message": (
            "Employee registered and encrypted facial reference template stored."
            if tpl_data is not None
            else "Employee registered without facial reference template."
        ),
        "employee": _employee_row_public(row),
        "face_check": (
            {
                "face_detected": True,
                "quality_score": tpl_data["quality_score"],
                "face_score": tpl_data["face_score"],
                "sharpness": tpl_data["sharpness"],
            }
            if tpl_data is not None
            else None
        ),
    }


class EmployeeUpdatePayload(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    job_role: str = Field(default="Unknown", max_length=64)
    department: str = Field(default="Unknown", max_length=80)
    contact_number: str = Field(default="", max_length=40)
    email: str = Field(default="", max_length=120)
    assigned_work_area: str = Field(default="", max_length=120)
    assigned_camera: str = Field(default="", max_length=100)
    shift_timing: str = Field(default="", max_length=80)
    status: str = Field(default="active", max_length=32)


@emp_router.put("/{employee_id}", dependencies=[Depends(require_admin)])
def update_employee(employee_id: str, payload: EmployeeUpdatePayload):
    emp_id = employee_id.strip().upper()
    _get_employee_full(emp_id)
    ts = now()
    q(
        """UPDATE employees SET
             full_name=?, job_role=?, department=?, contact_number=?, email=?,
             assigned_work_area=?, assigned_camera=?, shift_timing=?, status=?, updated_at=?
           WHERE employee_id=?""",
        (
            payload.full_name.strip(),
            payload.job_role.strip() or "Unknown",
            payload.department.strip() or "Unknown",
            payload.contact_number.strip(),
            payload.email.strip(),
            payload.assigned_work_area.strip(),
            payload.assigned_camera.strip(),
            payload.shift_timing.strip(),
            payload.status.strip() or "active",
            ts,
            emp_id,
        ),
    )
    # Keep historical linked detection display metadata in sync
    q(
        """UPDATE person_detections SET
             person_name=?, role=?, department=?, employee_status=?, assigned_work_area=?
           WHERE employee_id=?""",
        (
            payload.full_name.strip(),
            payload.job_role.strip() or "Unknown",
            payload.department.strip() or "Unknown",
            payload.status.strip() or "active",
            payload.assigned_work_area.strip(),
            emp_id,
        ),
    )
    face_engine.invalidate_template_cache()
    return {"success": True, "employee": _employee_row_public(_get_employee_full(emp_id))}


@emp_router.post("/{employee_id}/photo", dependencies=[Depends(require_admin)])
def upload_employee_photo(
    employee_id: str,
    consent_granted: bool = Form(False),
    photo: UploadFile = File(...),
):
    emp_id = employee_id.strip().upper()
    existing = _get_employee_full(emp_id)
    if not consent_granted and existing["consent_status"] != "granted":
        raise HTTPException(
            400,
            "Explicit employee consent is required to process and store a facial reference template.",
        )

    img = _decode_image(photo.file.read())
    try:
        tpl_data = face_engine.extract_registration_template(img)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))

    ts = now()
    old_photo = existing.get("photo_filename")
    new_photo = _save_protected_photo(img, tpl_data["face_box"])
    encrypted = face_engine.encrypt_embedding(tpl_data["embedding"])

    q(
        """UPDATE employees SET
             photo_filename=?, consent_status='granted',
             consent_timestamp=COALESCE(consent_timestamp, ?),
             consent_withdrawn_at=NULL, updated_at=?
           WHERE employee_id=?""",
        (new_photo, ts, ts, emp_id),
    )

    if q("SELECT id FROM employee_face_templates WHERE employee_id=?", (emp_id,)):
        q(
            """UPDATE employee_face_templates SET
                 model_name=?, encrypted_embedding=?, face_quality_score=?, updated_at=?
               WHERE employee_id=?""",
            (tpl_data["model_name"], encrypted, tpl_data["quality_score"], ts, emp_id),
        )
    else:
        q(
            """INSERT INTO employee_face_templates(
                 employee_id, model_name, encrypted_embedding, face_quality_score,
                 created_at, updated_at
               ) VALUES(?,?,?,?,?,?)""",
            (emp_id, tpl_data["model_name"], encrypted, tpl_data["quality_score"], ts, ts),
        )

    _remove_protected_photo(old_photo)
    face_engine.invalidate_template_cache()

    return {
        "success": True,
        "message": "Employee photo updated and encrypted facial template regenerated.",
        "employee": _employee_row_public(_get_employee_full(emp_id)),
        "face_check": {
            "face_detected": True,
            "quality_score": tpl_data["quality_score"],
            "face_score": tpl_data["face_score"],
            "sharpness": tpl_data["sharpness"],
        },
    }


@emp_router.post("/{employee_id}/consent/withdraw", dependencies=[Depends(require_admin)])
def withdraw_consent(employee_id: str):
    emp_id = employee_id.strip().upper()
    existing = _get_employee_full(emp_id)
    ts = now()
    q("DELETE FROM employee_face_templates WHERE employee_id=?", (emp_id,))
    _remove_protected_photo(existing.get("photo_filename"))
    q(
        """UPDATE employees SET
             photo_filename=NULL, consent_status='withdrawn',
             consent_withdrawn_at=?, updated_at=?
           WHERE employee_id=?""",
        (ts, ts, emp_id),
    )
    face_engine.invalidate_template_cache()
    return {
        "success": True,
        "message": "Consent withdrawn. Facial reference template and photo permanently deleted.",
        "employee": _employee_row_public(_get_employee_full(emp_id)),
    }


@emp_router.delete("/{employee_id}/face-template", dependencies=[Depends(require_admin)])
def delete_face_template(employee_id: str):
    emp_id = employee_id.strip().upper()
    existing = _get_employee_full(emp_id)
    q("DELETE FROM employee_face_templates WHERE employee_id=?", (emp_id,))
    _remove_protected_photo(existing.get("photo_filename"))
    q(
        "UPDATE employees SET photo_filename=NULL, updated_at=? WHERE employee_id=?",
        (now(), emp_id),
    )
    face_engine.invalidate_template_cache()
    return {
        "success": True,
        "message": "Facial reference template deleted.",
        "employee": _employee_row_public(_get_employee_full(emp_id)),
    }


@emp_router.delete("/{employee_id}", dependencies=[Depends(require_admin)])
def delete_employee(employee_id: str):
    emp_id = employee_id.strip().upper()
    existing = _get_employee_full(emp_id)
    q("DELETE FROM employee_face_templates WHERE employee_id=?", (emp_id,))
    q("DELETE FROM employees WHERE employee_id=?", (emp_id,))
    _remove_protected_photo(existing.get("photo_filename"))
    face_engine.invalidate_template_cache()
    return {"success": True, "message": f"Employee '{emp_id}' deleted."}


@emp_router.get("/{employee_id}/photo", dependencies=[Depends(require_admin)])
def get_employee_photo(employee_id: str):
    emp_id = employee_id.strip().upper()
    rows = q("SELECT photo_filename FROM employees WHERE employee_id=?", (emp_id,))
    if not rows or not rows[0]["photo_filename"]:
        raise HTTPException(404, "Employee photo not available.")
    path = face_engine.PROTECTED_PHOTOS_DIR / rows[0]["photo_filename"]
    if not path.exists():
        raise HTTPException(404, "Employee photo file missing.")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@emp_router.get("/{employee_id}/history", dependencies=[Depends(require_admin)])
def get_employee_history(employee_id: str):
    emp_id = employee_id.strip().upper()
    emp = _employee_row_public(_get_employee_full(emp_id))
    detections = q(
        """SELECT id, person_id, employee_id, person_name, role, department, camera, time,
                  image, helmet_status, vest_status, gloves_status, boots_status,
                  goggles_status, compliance_status, violations_json, confidence,
                  identification_status, match_confidence, manual_verified
           FROM person_detections
           WHERE employee_id=?
           ORDER BY time DESC, id DESC
           LIMIT 100""",
        (emp_id,),
    )
    for d in detections:
        try:
            d["violations"] = json.loads(d.get("violations_json") or "[]")
        except Exception:
            d["violations"] = []
    identifications = q(
        """SELECT * FROM employee_identifications
           WHERE employee_id=? OR candidate_employee_id=?
           ORDER BY time DESC, id DESC
           LIMIT 100""",
        (emp_id, emp_id),
    )
    return {
        "employee": emp,
        "detections": detections,
        "identifications": identifications,
    }


# ---------------- Identifications Log & Manual Verification ----------------

@id_router.get("/identifications", dependencies=[Depends(require_admin)])
def list_identifications(
    status: str = "",
    employee_id: str = "",
    camera: str = "",
    limit: int = 150,
):
    limit = max(1, min(limit, 500))
    clauses = []
    params = []
    if status.strip():
        clauses.append("LOWER(ei.identification_status)=?")
        params.append(status.strip().lower())
    if employee_id.strip():
        clauses.append("UPPER(ei.employee_id)=?")
        params.append(employee_id.strip().upper())
    if camera.strip():
        clauses.append("LOWER(ei.camera)=?")
        params.append(camera.strip().lower())
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return q(
        f"""SELECT ei.*, e.full_name AS employee_name, e.job_role, e.department,
                   ce.full_name AS candidate_name
            FROM employee_identifications ei
            LEFT JOIN employees e ON e.employee_id = ei.employee_id
            LEFT JOIN employees ce ON ce.employee_id = ei.candidate_employee_id
            {where}
            ORDER BY ei.time DESC, ei.id DESC
            LIMIT ?""",
        (*params, limit),
    )


class ManualVerifyPayload(BaseModel):
    employee_id: str = Field(min_length=1, max_length=64)
    notes: str = Field(default="", max_length=250)


@id_router.post("/detections/people/{detection_id}/verify", dependencies=[Depends(require_admin)])
def manual_verify_detection(detection_id: int, payload: ManualVerifyPayload):
    det_rows = q("SELECT * FROM person_detections WHERE id=?", (detection_id,))
    if not det_rows:
        raise HTTPException(404, "Person detection not found.")

    emp_id = payload.employee_id.strip().upper()
    emp = _get_employee_full(emp_id)
    ts = now()

    q(
        """UPDATE person_detections SET
             person_id=?, employee_id=?, person_name=?, role=?, department=?,
             employee_status=?, assigned_work_area=?,
             identification_status='Manually Verified', manual_verified=1
           WHERE id=?""",
        (
            emp_id,
            emp_id,
            emp["full_name"],
            emp["job_role"] or "Unknown",
            emp["department"] or "Unknown",
            emp["status"] or "active",
            emp.get("assigned_work_area") or "",
            detection_id,
        ),
    )
    q("UPDATE ppe_violations SET employee_id=? WHERE person_detection_id=?", (emp_id, detection_id))

    existing_id_log = q(
        "SELECT id FROM employee_identifications WHERE person_detection_id=?",
        (detection_id,),
    )
    if existing_id_log:
        q(
            """UPDATE employee_identifications SET
                 employee_id=?, identification_status='Manually Verified',
                 manual_verified=1, verified_by='admin', notes=?
               WHERE person_detection_id=?""",
            (emp_id, payload.notes.strip(), detection_id),
        )
    else:
        q(
            """INSERT INTO employee_identifications(
                 employee_id, candidate_employee_id, person_detection_id,
                 camera, camera_id, time, identification_status,
                 manual_verified, verified_by, notes, snapshot_image
               ) VALUES(?,?,?,?,?,?,?,1,'admin',?,?)""",
            (
                emp_id,
                emp_id,
                detection_id,
                det_rows[0]["camera"],
                det_rows[0]["camera_id"],
                ts,
                "Manually Verified",
                payload.notes.strip(),
                det_rows[0]["image"],
            ),
        )

    return {
        "success": True,
        "employee_id": emp_id,
        "employee_name": emp["full_name"],
        "identification_status": "Manually Verified",
    }
