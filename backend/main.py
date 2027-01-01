import base64
import json
import uuid
import cv2
import numpy as np
import subprocess
import imageio_ffmpeg

from fastapi import FastAPI, UploadFile, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from database import q, ROOT
from detection import detect, annotate, MODELS
from alerts import record, identify_people_in_frame, now
import camera
import employees
import face_engine
import sessions
import session_tracker


app = FastAPI(title="SITE GUARD AI")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)

app.include_router(camera.router)
app.include_router(employees.auth_router)
app.include_router(employees.emp_router)
app.include_router(employees.id_router)
app.include_router(sessions.router)

app.mount(
    "/outputs",
    StaticFiles(directory=ROOT / "outputs"),
    name="outputs"
)


def decode(data):
    img = cv2.imdecode(
        np.frombuffer(data, np.uint8),
        cv2.IMREAD_COLOR
    )

    if img is None:
        raise HTTPException(400, "Not a readable image")

    return img


def _ppe_status(value):
    if value is None or str(value).strip().lower() in (
        "", "unknown", "none", "null"
    ):
        return "Not Found"

    return value


@app.get("/health")
def health():
    fe = face_engine.engine_status()

    return {
        "ok": True,
        "classes": sorted({
            n for m in MODELS for n in m.names.values()
        }),
        "custom_models": len(MODELS) - 1,
        "face_engine": fe
    }


def _serialize_live_identifications(people_analyzed):
    out = []

    for p in people_analyzed:
        face = p.get("face") or {}

        verified = (
            face.get("identification_status") == "Verified Match"
        )

        out.append({
            "person_box": p.get("box"),
            "face_box": face.get("face_box"),

            "identification_status": (
                "Verified Match" if verified
                else face.get(
                    "identification_status",
                    "Unknown Person"
                )
            ),

            "employee_id": (
                face.get("employee_id") if verified else None
            ),

            "employee_name": (
                face.get("employee_name", "Unknown Person")
                if verified else "Unknown Person"
            ),

            "job_role": (
                face.get("job_role", "Unknown")
                if verified else "Unknown"
            ),

            "department": (
                face.get("department", "Unknown")
                if verified else "Unknown"
            ),

            "employee_status": (
                face.get("employee_status") if verified else None
            ),

            "match_confidence": face.get(
                "match_confidence", 0.0
            ),

            "similarity_score": face.get("similarity_score"),

            "helmet_status": _ppe_status(
                p.get("helmet_status")
            ),

            "vest_status": _ppe_status(
                p.get("vest_status")
            ),

            "gloves_status": _ppe_status(
                p.get("gloves_status")
            ),

            "boots_status": _ppe_status(
                p.get("boots_status")
            ),

            "goggles_status": _ppe_status(
                p.get("goggles_status")
            ),

            "compliance_status": p.get(
                "compliance_status", "Unverified"
            ),

            "violations": p.get("violations", [])
        })

    return out


@app.post("/detect/image")
def image(
    file: UploadFile,
    conf: float = 0.4,
    zone: str = "",
    cooldown: int = 15,
    camera: str = "upload",
    person_id: str = "",
    face_threshold: float | None = None
):
    img = decode(file.file.read())

    d = detect(img, conf, zone)

    people_analyzed, _ = identify_people_in_frame(
        img,
        d,
        threshold=face_threshold
    )

    people_saved = record(
        img,
        d,
        camera or "upload",
        cooldown,
        person_cooldown=0,
        person_id=person_id,
        is_upload=True,
        people_analyzed=people_analyzed,
        face_threshold=face_threshold
    )

    jpg = cv2.imencode(
        ".jpg",
        annotate(img.copy(), d)
    )[1]

    return {
        "detections": d,
        "identifications": _serialize_live_identifications(
            people_analyzed
        ),
        "person_detections": people_saved,
        "width": img.shape[1],
        "height": img.shape[0],
        "annotated": "data:image/jpeg;base64," +
        base64.b64encode(jpg).decode()
    }


@app.post("/detect/video")
def video(
    file: UploadFile,
    conf: float = 0.4,
    zone: str = ""
):
    ext = (file.filename or "").lower().rsplit(".", 1)[-1]

    if ext not in ("mp4", "avi", "mov", "webm"):
        raise HTTPException(
            400,
            "Use MP4, AVI, MOV or WEBM"
        )

    src = ROOT / "uploads" / f"{uuid.uuid4().hex}.{ext}"

    video_id = uuid.uuid4().hex

    raw_output = ROOT / "outputs" / f"{video_id}_raw.mp4"
    final_output = ROOT / "outputs" / f"{video_id}.mp4"

    src.write_bytes(file.file.read())

    cap = cv2.VideoCapture(str(src))

    if not cap.isOpened():
        src.unlink(missing_ok=True)
        raise HTTPException(400, "Cannot open uploaded video")

    out = None
    frames = 0

    fps = cap.get(cv2.CAP_PROP_FPS)

    if not fps or not np.isfinite(fps) or fps <= 0:
        fps = 25

    try:
        while True:
            ok, frame = cap.read()

            if not ok:
                break

            if out is None:
                height, width = frame.shape[:2]

                out = cv2.VideoWriter(
                    str(raw_output),
                    cv2.VideoWriter_fourcc(*"mp4v"),
                    fps,
                    (width, height)
                )

                if not out.isOpened():
                    raise HTTPException(
                        500,
                        "Could not create temporary video"
                    )

            detections = detect(frame, conf, zone)

            if frames % max(1, int(fps)) == 0:
                record(frame, detections, "video")

            annotated = annotate(frame, detections)

            out.write(annotated)

            frames += 1

    finally:
        cap.release()

        if out:
            out.release()

        src.unlink(missing_ok=True)

    if not frames or not raw_output.exists():
        raise HTTPException(
            400,
            "Could not process uploaded video"
        )

    try:
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

        command = [
            ffmpeg,
            "-y",
            "-i", str(raw_output),
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-movflags", "+faststart",
            "-an",
            str(final_output)
        ]

        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=1800
        )

        if result.returncode != 0:
            raise RuntimeError(result.stderr[-2000:])

        if not final_output.exists() or final_output.stat().st_size == 0:
            raise RuntimeError("H.264 output file was not created")

    except Exception as e:
        final_output.unlink(missing_ok=True)

        raise HTTPException(
            500,
            f"Video conversion failed: {str(e)}"
        )

    finally:
        raw_output.unlink(missing_ok=True)

    return {
        "url": f"/outputs/{video_id}.mp4",
        "frames": frames,
        "codec": "H.264"
    }


@app.websocket("/ws")
async def live(
    ws: WebSocket,
    conf: float = 0.4,
    zone: str = "",
    camera: str = "webcam",
    cooldown: int = 15,
    session_id: str = ""
):
    if ws.headers.get("origin") != "http://localhost:5173":
        return await ws.close()

    await ws.accept()

    active_sid = session_id.strip()

    if not active_sid:
        active_sid = session_tracker.start_session(
            camera
        )["session_id"]

    def run(data):
        if not data:
            return None

        img = cv2.imdecode(
            np.frombuffer(data, np.uint8),
            cv2.IMREAD_COLOR
        )

        if img is None:
            return None

        d = detect(img, conf, zone)

        people_analyzed, _ = identify_people_in_frame(img, d)

        record(
            img,
            d,
            camera,
            cooldown,
            people_analyzed=people_analyzed,
            record_people=False
        )

        session_reports = session_tracker.update_session(
            active_sid,
            img,
            people_analyzed,
            camera
        )

        return {
            "session_id": active_sid,
            "detections": d,
            "identifications": _serialize_live_identifications(
                people_analyzed
            ),
            "session_reports": session_reports,
            "width": img.shape[1],
            "height": img.shape[0]
        }

    try:
        while True:
            data = await ws.receive_bytes()

            result = await run_in_threadpool(run, data)

            if result is not None:
                await ws.send_json(result)

    except WebSocketDisconnect:
        pass

    finally:
        await run_in_threadpool(
            session_tracker.stop_session,
            active_sid
        )


@app.get("/incidents")
def incidents():
    return q(
        "SELECT * FROM incidents ORDER BY id DESC LIMIT 500"
    )


@app.post("/incidents/{i}/ack")
def ack(i: int):
    q(
        "UPDATE incidents SET ack=1 WHERE id=?",
        (i,)
    )

    return {}


@app.get("/analytics")
def analytics():
    s = q(
        """
        SELECT COUNT(*) n,
        SUM(violations>0) bad,
        SUM(people) people
        FROM scans
        WHERE people>0 OR violations>0
        """
    )[0]

    reg_emp = q(
        "SELECT COUNT(*) n FROM employees"
    )[0]["n"]

    sess_count = q(
        "SELECT COUNT(*) n FROM scan_sessions"
    )[0]["n"]

    rep_count = q(
        "SELECT COUNT(*) n FROM session_employee_reports"
    )[0]["n"]

    if rep_count > 0:
        total_pd = rep_count

        identified_emp = q(
            """
            SELECT COUNT(DISTINCT employee_id) n
            FROM session_employee_reports
            WHERE employee_id IS NOT NULL
            AND employee_id != ''
            """
        )[0]["n"]

        unknown_persons = q(
            """
            SELECT COUNT(*) n
            FROM session_employee_reports
            WHERE employee_id IS NULL
            OR employee_id = ''
            """
        )[0]["n"]

        emp_latest = q(
            """
            SELECT r.employee_id, r.compliance_status
            FROM session_employee_reports r
            JOIN (
                SELECT employee_id, MAX(id) AS max_id
                FROM session_employee_reports
                WHERE employee_id IS NOT NULL
                AND employee_id != ''
                GROUP BY employee_id
            ) latest ON latest.max_id = r.id
            """
        )

        compliant_emp = sum(
            1 for r in emp_latest
            if r["compliance_status"] == "COMPLIANT"
        )

        non_compliant_emp = sum(
            1 for r in emp_latest
            if r["compliance_status"] == "NON-COMPLIANT"
        )

    else:
        total_pd = q(
            "SELECT COUNT(*) n FROM person_detections"
        )[0]["n"]

        identified_emp = q(
            """
            SELECT COUNT(DISTINCT employee_id) n
            FROM person_detections
            WHERE employee_id IS NOT NULL
            AND employee_id != ''
            """
        )[0]["n"]

        unknown_persons = q(
            """
            SELECT COUNT(*) n
            FROM person_detections
            WHERE employee_id IS NULL
            OR employee_id = ''
            """
        )[0]["n"]

        emp_latest = q(
            """
            SELECT pd.employee_id, pd.compliance_status
            FROM person_detections pd
            JOIN (
                SELECT employee_id, MAX(id) AS max_id
                FROM person_detections
                WHERE employee_id IS NOT NULL
                AND employee_id != ''
                GROUP BY employee_id
            ) latest ON latest.max_id = pd.id
            """
        )

        compliant_emp = sum(
            1 for r in emp_latest
            if r["compliance_status"] == "Compliant"
        )

        non_compliant_emp = sum(
            1 for r in emp_latest
            if r["compliance_status"] == "Non-Compliant"
        )

    return {
        "scans": s["n"],
        "people": s["people"] or 0,

        "compliance": round(
            100 * (1 - (s["bad"] or 0) / s["n"])
        ) if s["n"] else None,

        "cameras": q(
            "SELECT COUNT(*) n FROM cameras WHERE status='online'"
        )[0]["n"],

        "scan_sessions": sess_count,
        "registered_employees": reg_emp,
        "identified_employees": identified_emp,
        "unknown_persons": unknown_persons,
        "total_person_detections": total_pd,
        "compliant_employees": compliant_emp,
        "non_compliant_employees": non_compliant_emp,
    }


def _safe_json(text, default):
    try:
        return json.loads(text) if text else default
    except Exception:
        return default


def _missing_equipment(row, other_ppe):
    missing = []

    checks = [
        ("helmet_status", "Helmet"),
        ("vest_status", "Safety Vest"),
        ("gloves_status", "Gloves"),
        ("boots_status", "Safety Shoes"),
        ("goggles_status", "Goggles"),
    ]

    for col, label in checks:
        status = _ppe_status(row.get(col))

        if status in ("Not Detected", "Not Found"):
            missing.append(label)

    for k, v in (other_ppe or {}).items():
        if v in ("Not Detected", "Not Found", "Unknown"):
            missing.append(k)

    return missing


def _format_person_detection(r, emp_photo_set=None):
    other_ppe = _safe_json(
        r.get("other_ppe_json"),
        {}
    )

    violations = _safe_json(
        r.get("violations_json"),
        []
    )

    box = _safe_json(
        r.get("box_json"),
        []
    )

    face_box = _safe_json(
        r.get("face_box_json"),
        []
    )

    missing = _missing_equipment(r, other_ppe)

    emp_id = r.get("employee_id") or None

    id_status = r.get("identification_status") or (
        "Verified Match" if emp_id else "Unknown Person"
    )

    has_emp_photo = bool(
        emp_id and emp_photo_set and emp_id in emp_photo_set
    )

    return {
        "id": r["id"],
        "person_id": r["person_id"],
        "employee_id": emp_id,

        "person_name": r["person_name"] or (
            "Unknown Person" if not emp_id else r["person_id"]
        ),

        "role": r["role"] or "Unknown",
        "department": r.get("department") or "Unknown",

        "employee_status": r.get("employee_status") or (
            "active" if emp_id else None
        ),

        "assigned_work_area": r.get("assigned_work_area") or "",
        "identification_status": id_status,
        "match_confidence": r.get("match_confidence"),
        "similarity_score": r.get("similarity_score"),
        "manual_verified": bool(r.get("manual_verified")),
        "has_employee_photo": has_emp_photo,

        "camera": r["camera"],
        "camera_id": r["camera_id"],
        "time": r["time"],
        "image": r["image"],

        "helmet_status": _ppe_status(
            r.get("helmet_status")
        ),

        "vest_status": _ppe_status(
            r.get("vest_status")
        ),

        "gloves_status": _ppe_status(
            r.get("gloves_status")
        ),

        "boots_status": _ppe_status(
            r.get("boots_status")
        ),

        "goggles_status": _ppe_status(
            r.get("goggles_status")
        ),

        "other_ppe": other_ppe,
        "compliance_status": r.get(
            "compliance_status"
        ) or "Unverified",

        "violations": violations,
        "violation_count": len(violations),
        "missing_equipment": missing,

        "confidence": float(r["confidence"] or 0.0),
        "box": box,
        "face_box": face_box,

        "source_incident_id": r.get(
            "source_incident_id"
        ),
    }


class PersonRecord(BaseModel):
    person_id: str = Field(
        min_length=1,
        max_length=64
    )

    name: str = Field(
        default="Unknown",
        max_length=120
    )

    role: str = Field(
        default="Unknown",
        max_length=64
    )

    notes: str = Field(
        default="",
        max_length=300
    )


class AssignPersonRequest(BaseModel):
    person_id: str = Field(
        min_length=1,
        max_length=64
    )

    name: str | None = Field(
        default=None,
        max_length=120
    )

    role: str | None = Field(
        default=None,
        max_length=64
    )


@app.get("/detections/people")
def list_person_detections(
    search: str = "",
    role: str = "",
    camera: str = "",
    status: str = "",
    date: str = "",
    limit: int = 200
):
    limit = max(1, min(limit, 1000))

    all_rows = q(
        """
        SELECT person_id, role, camera, camera_id,
        time, compliance_status
        FROM person_detections
        """
    )

    roles = sorted({
        (r["role"] or "Unknown")
        for r in all_rows
    })

    cameras = sorted({
        r["camera"]
        for r in all_rows
        if r["camera"]
    })

    dates = sorted({
        (r["time"] or "")[:10]
        for r in all_rows
        if r["time"]
    }, reverse=True)

    clauses = []
    params = []

    if search.strip():
        like = f"%{search.strip().lower()}%"

        clauses.append(
            """
            (
                LOWER(person_id) LIKE ?
                OR LOWER(person_name) LIKE ?
                OR LOWER(COALESCE(employee_id,'')) LIKE ?
                OR LOWER(COALESCE(department,'')) LIKE ?
            )
            """
        )

        params.extend([
            like,
            like,
            like,
            like
        ])

    if role.strip():
        clauses.append("LOWER(role) = ?")
        params.append(role.strip().lower())

    if camera.strip():
        cam_val = camera.strip().lower()

        clauses.append(
            "(LOWER(camera) = ? OR CAST(camera_id AS TEXT) = ?)"
        )

        params.extend([
            cam_val,
            cam_val
        ])

    if status.strip():
        clauses.append("LOWER(compliance_status) = ?")
        params.append(status.strip().lower())

    if date.strip():
        clauses.append("time LIKE ?")
        params.append(f"{date.strip()}%")

    where = (
        f"WHERE {' AND '.join(clauses)}"
        if clauses else ""
    )

    rows = q(
        f"""
        SELECT *
        FROM person_detections
        {where}
        ORDER BY time DESC, id DESC
        LIMIT ?
        """,
        (*params, limit),
    )

    emp_photo_set = {
        e["employee_id"]
        for e in q(
            """
            SELECT employee_id
            FROM employees
            WHERE photo_filename IS NOT NULL
            AND photo_filename != ''
            """
        )
    }

    items = [
        _format_person_detection(
            r,
            emp_photo_set=emp_photo_set
        )
        for r in rows
    ]

    card_map = {}

    for item in items:
        key = (
            f"EMP:{item['employee_id']}"
            if item["employee_id"]
            else f"PID:{item['person_id']}"
        )

        if key not in card_map:
            card_map[key] = {
                "card_key": key,
                "is_identified": bool(item["employee_id"]),
                "employee_id": item["employee_id"],
                "person_id": item["person_id"],
                "person_name": item["person_name"],
                "role": item["role"],
                "department": item["department"],
                "employee_status": item["employee_status"],
                "assigned_work_area": item["assigned_work_area"],
                "identification_status": item["identification_status"],
                "match_confidence": item["match_confidence"],
                "has_employee_photo": item["has_employee_photo"],
                "camera": item["camera"],
                "camera_id": item["camera_id"],
                "image": item["image"],

                "helmet_status": item["helmet_status"],
                "vest_status": item["vest_status"],
                "gloves_status": item["gloves_status"],
                "boots_status": item["boots_status"],
                "goggles_status": item["goggles_status"],

                "compliance_status": item["compliance_status"],
                "missing_equipment": list(
                    item["missing_equipment"]
                ),
                "violations": list(item["violations"]),
                "violation_count": item["violation_count"],
                "detection_count": 1,
                "last_detected": item["time"],
                "latest_confidence": item["confidence"],
                "latest_detection_id": item["id"],
            }

        else:
            c = card_map[key]

            c["detection_count"] += 1
            c["violation_count"] += item["violation_count"]

            for v in item["violations"]:
                if v not in c["violations"]:
                    c["violations"].append(v)

            if (
                c["person_name"] in ("Unknown", "Unknown Person")
                and item["person_name"] not in (
                    "Unknown",
                    "Unknown Person"
                )
            ):
                c["person_name"] = item["person_name"]

            if (
                c["role"] == "Unknown"
                and item["role"] != "Unknown"
            ):
                c["role"] = item["role"]

    cards = list(card_map.values())

    identified_cards = [
        c for c in cards
        if c["is_identified"]
    ]

    unknown_cards = [
        c for c in cards
        if not c["is_identified"]
    ]

    return {
        "items": items,
        "cards": cards,
        "identified_cards": identified_cards,
        "unknown_cards": unknown_cards,

        "summary": {
            "total_detections": len(items),
            "unique_persons": len(cards),
            "identified_employees": len(identified_cards),
            "unknown_persons": len(unknown_cards),

            "compliant": sum(
                1 for x in items
                if x["compliance_status"] == "Compliant"
            ),

            "non_compliant": sum(
                1 for x in items
                if x["compliance_status"] == "Non-Compliant"
            ),

            "unverified": sum(
                1 for x in items
                if x["compliance_status"] == "Unverified"
            ),
        },

        "filters": {
            "roles": roles,
            "cameras": cameras,
            "dates": dates,
        },
    }


@app.get("/detections/people/{detection_id}")
def get_person_detection(detection_id: int):
    rows = q(
        "SELECT * FROM person_detections WHERE id=?",
        (detection_id,)
    )

    if not rows:
        raise HTTPException(
            404,
            "Person detection not found"
        )

    return _format_person_detection(rows[0])


@app.patch("/detections/people/{detection_id}/assign")
def assign_person_to_detection(
    detection_id: int,
    payload: AssignPersonRequest
):
    rows = q(
        "SELECT * FROM person_detections WHERE id=?",
        (detection_id,)
    )

    if not rows:
        raise HTTPException(
            404,
            "Person detection not found"
        )

    pid = payload.person_id.strip()

    existing = q(
        "SELECT * FROM persons WHERE person_id=?",
        (pid,)
    )

    if payload.name is not None or payload.role is not None:
        name = (
            payload.name
            or (existing[0]["name"] if existing else "Unknown")
        ).strip() or "Unknown"

        role = (
            payload.role
            or (existing[0]["role"] if existing else "Unknown")
        ).strip() or "Unknown"

        if existing:
            q(
                """
                UPDATE persons
                SET name=?, role=?
                WHERE person_id=?
                """,
                (name, role, pid),
            )

        else:
            q(
                """
                INSERT INTO persons(
                    person_id, name, role, notes, created_at
                )
                VALUES(?,?,?,?,?)
                """,
                (pid, name, role, "", now()),
            )

    elif existing:
        name = existing[0]["name"] or "Unknown"
        role = existing[0]["role"] or "Unknown"

    else:
        name = "Unknown"
        role = "Unknown"

    q(
        """
        UPDATE person_detections
        SET person_id=?, person_name=?, role=?
        WHERE id=?
        """,
        (pid, name, role, detection_id),
    )

    updated = q(
        "SELECT * FROM person_detections WHERE id=?",
        (detection_id,)
    )[0]

    return {
        "success": True,
        "item": _format_person_detection(updated)
    }


@app.get("/persons")
def list_persons():
    return q(
        """
        SELECT *
        FROM persons
        ORDER BY created_at DESC, person_id ASC
        """
    )


@app.post("/persons")
def upsert_person(p: PersonRecord):
    pid = p.person_id.strip()
    name = p.name.strip() or "Unknown"
    role = p.role.strip() or "Unknown"
    notes = p.notes.strip()

    existing = q(
        "SELECT person_id FROM persons WHERE person_id=?",
        (pid,)
    )

    if existing:
        q(
            """
            UPDATE persons
            SET name=?, role=?, notes=?
            WHERE person_id=?
            """,
            (name, role, notes, pid),
        )

    else:
        q(
            """
            INSERT INTO persons(
                person_id, name, role, notes, created_at
            )
            VALUES(?,?,?,?,?)
            """,
            (pid, name, role, notes, now()),
        )

    q(
        """
        UPDATE person_detections
        SET person_name=?, role=?
        WHERE person_id=?
        """,
        (name, role, pid),
    )

    return {
        "success": True,
        "person_id": pid,
        "name": name,
        "role": role
    }


@app.delete("/persons/{person_id}")
def delete_person(person_id: str):
    existing = q(
        "SELECT person_id FROM persons WHERE person_id=?",
        (person_id,)
    )

    if not existing:
        raise HTTPException(
            404,
            "Person not found"
        )

    q(
        "DELETE FROM persons WHERE person_id=?",
        (person_id,)
    )

    return {"success": True}