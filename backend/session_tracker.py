import json
import threading
import time
import uuid
import cv2
from datetime import datetime

from database import ROOT, q
from detection import crop_person

_LOCK = threading.Lock()
_ACTIVE = {}  # session_id -> session runtime dict

REQUIRED_PPE = [
    ("helmet", "Helmet"),
    ("vest", "Safety Vest"),
    ("gloves", "Gloves"),
    ("boots", "Safety Shoes"),
]
OPTIONAL_PPE = [
    ("goggles", "Goggles"),
]
ALL_PPE = REQUIRED_PPE + OPTIONAL_PPE


def _now_iso():
    return datetime.now().isoformat(timespec="seconds")


def _parse_iso(ts: str | None) -> float:
    if not ts:
        return time.time()
    try:
        return datetime.fromisoformat(ts).timestamp()
    except Exception:
        return time.time()


def _lookup_camera_id(camera: str):
    if not camera:
        return None
    rows = q("SELECT id FROM cameras WHERE LOWER(TRIM(name))=?", (camera.strip().lower(),))
    return rows[0]["id"] if rows else None


def _new_ppe_counts():
    return {
        key: {"detected": 0, "not_detected": 0}
        for key, _ in ALL_PPE
    }


def _compute_ppe_status(counts: dict, key: str) -> str:
    c = counts.get(key) or {"detected": 0, "not_detected": 0}
    d = int(c.get("detected", 0))
    m = int(c.get("not_detected", 0))
    if d == 0 and m == 0:
        return "UNKNOWN"
    if m > 0 and d == 0:
        return "NOT DETECTED"
    if d > 0 and m == 0:
        return "DETECTED"
    # Mixed detections across frames: safety-first consensus
    return "NOT DETECTED" if (m / (d + m)) >= 0.35 else "DETECTED"


def _compute_report_summary(entry: dict) -> dict:
    counts = entry["ppe_counts"]
    statuses = {key: _compute_ppe_status(counts, key) for key, _ in ALL_PPE}
    missing = [label for key, label in REQUIRED_PPE if statuses[key] == "NOT DETECTED"]
    violations = list(entry["violations"])

    # Ensure missing required PPE is represented clearly in violations
    for key, label in REQUIRED_PPE:
        if statuses[key] == "NOT DETECTED":
            v_lbl = f"no_{key}"
            if v_lbl not in violations and f"no-{key}" not in violations:
                violations.append(v_lbl)

    has_restricted = any("restricted" in str(v).lower() for v in violations)
    if missing or has_restricted:
        compliance = "NON-COMPLIANT"
    elif all(statuses[key] == "DETECTED" for key, _ in REQUIRED_PPE):
        compliance = "COMPLIANT"
    else:
        compliance = "UNVERIFIED"

    return {
        "helmet_status": statuses["helmet"],
        "vest_status": statuses["vest"],
        "gloves_status": statuses["gloves"],
        "boots_status": statuses["boots"],
        "goggles_status": statuses["goggles"],
        "missing_equipment": missing,
        "violations": violations,
        "total_violations": len(missing) + (1 if has_restricted else 0),
        "compliance_status": compliance,
    }


def _safe_json(val, default):
    if isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(val) if val else default
    except Exception:
        return default


def _format_report_row(r: dict, emp_photo_set=None) -> dict:
    emp_id = r.get("employee_id") or None
    return {
        "id": r["id"],
        "session_id": r["session_id"],
        "report_key": r["report_key"],
        "is_identified": bool(emp_id),
        "employee_id": emp_id,
        "employee_name": r["employee_name"] or ("Unknown Person" if not emp_id else emp_id),
        "job_role": r["job_role"] or "Unknown",
        "department": r["department"] or "Unknown",
        "camera": r["camera"],
        "camera_id": r.get("camera_id"),
        "snapshot_image": r.get("snapshot_image"),
        "has_employee_photo": bool(emp_id and emp_photo_set and emp_id in emp_photo_set),
        "identification_status": r.get("identification_status") or ("Verified Match" if emp_id else "Unknown Person"),
        "best_match_confidence": float(r.get("best_match_confidence") or 0.0),
        "best_similarity_score": r.get("best_similarity_score"),
        "first_detected_time": r["first_detected_time"],
        "last_detected_time": r["last_detected_time"],
        "duration_seconds": round(float(r.get("duration_seconds") or 0.0), 1),
        "frames_detected": int(r.get("frames_detected") or 1),
        "helmet_status": r.get("helmet_status") or "UNKNOWN",
        "vest_status": r.get("vest_status") or "UNKNOWN",
        "gloves_status": r.get("gloves_status") or "UNKNOWN",
        "boots_status": r.get("boots_status") or "UNKNOWN",
        "goggles_status": r.get("goggles_status") or "UNKNOWN",
        "ppe_counts": _safe_json(r.get("ppe_counts_json"), {}),
        "missing_equipment": _safe_json(r.get("missing_equipment_json"), []),
        "violations": _safe_json(r.get("violations_json"), []),
        "total_violations": int(r.get("total_violations") or 0),
        "compliance_status": r.get("compliance_status") or "UNVERIFIED",
        "manual_verified": bool(r.get("manual_verified")),
        "scan_start_time": r.get("scan_start_time") or r["first_detected_time"],
        "scan_end_time": r.get("scan_end_time"),
        "session_status": r.get("session_status") or "completed",
        "updated_at": r.get("updated_at"),
    }


def _persist_entry(session: dict, entry: dict):
    summary = _compute_report_summary(entry)
    now_str = _now_iso()
    dur = max(0.0, _parse_iso(entry["last_detected_time"]) - _parse_iso(entry["first_detected_time"]))
    entry["duration_seconds"] = round(dur, 1)

    q(
        """INSERT INTO session_employee_reports(
            session_id, report_key, employee_id, employee_name, job_role, department,
            camera, camera_id, snapshot_image, identification_status,
            best_match_confidence, best_similarity_score,
            first_detected_time, last_detected_time, duration_seconds, frames_detected,
            helmet_status, vest_status, gloves_status, boots_status, goggles_status,
            ppe_counts_json, missing_equipment_json, violations_json, total_violations,
            compliance_status, manual_verified, updated_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(session_id, report_key) DO UPDATE SET
            employee_id=excluded.employee_id,
            employee_name=excluded.employee_name,
            job_role=excluded.job_role,
            department=excluded.department,
            snapshot_image=excluded.snapshot_image,
            identification_status=excluded.identification_status,
            best_match_confidence=excluded.best_match_confidence,
            best_similarity_score=excluded.best_similarity_score,
            first_detected_time=excluded.first_detected_time,
            last_detected_time=excluded.last_detected_time,
            duration_seconds=excluded.duration_seconds,
            frames_detected=excluded.frames_detected,
            helmet_status=excluded.helmet_status,
            vest_status=excluded.vest_status,
            gloves_status=excluded.gloves_status,
            boots_status=excluded.boots_status,
            goggles_status=excluded.goggles_status,
            ppe_counts_json=excluded.ppe_counts_json,
            missing_equipment_json=excluded.missing_equipment_json,
            violations_json=excluded.violations_json,
            total_violations=excluded.total_violations,
            compliance_status=excluded.compliance_status,
            updated_at=excluded.updated_at""",
        (
            session["session_id"],
            entry["report_key"],
            entry["employee_id"],
            entry["employee_name"],
            entry["job_role"],
            entry["department"],
            session["camera"],
            session["camera_id"],
            entry["snapshot_image"],
            entry["identification_status"],
            float(entry["best_match_confidence"]),
            entry["best_similarity_score"],
            entry["first_detected_time"],
            entry["last_detected_time"],
            entry["duration_seconds"],
            entry["frames_detected"],
            summary["helmet_status"],
            summary["vest_status"],
            summary["gloves_status"],
            summary["boots_status"],
            summary["goggles_status"],
            json.dumps(entry["ppe_counts"]),
            json.dumps(summary["missing_equipment"]),
            json.dumps(summary["violations"]),
            summary["total_violations"],
            summary["compliance_status"],
            int(entry.get("manual_verified", 0)),
            now_str,
        ),
    )
    entry.update(summary)
    entry["last_flush_ts"] = time.time()


def _serialize_live_entry(session: dict, entry: dict) -> dict:
    summary = _compute_report_summary(entry)
    return {
        "session_id": session["session_id"],
        "report_key": entry["report_key"],
        "is_identified": bool(entry["employee_id"]),
        "employee_id": entry["employee_id"],
        "employee_name": entry["employee_name"],
        "job_role": entry["job_role"],
        "department": entry["department"],
        "camera": session["camera"],
        "snapshot_image": entry["snapshot_image"],
        "identification_status": entry["identification_status"],
        "best_match_confidence": round(float(entry["best_match_confidence"] or 0.0), 4),
        "first_detected_time": entry["first_detected_time"],
        "last_detected_time": entry["last_detected_time"],
        "duration_seconds": round(float(entry.get("duration_seconds") or 0.0), 1),
        "frames_detected": entry["frames_detected"],
        **summary,
    }


def start_session(camera: str = "lab") -> dict:
    cam = (camera or "lab").strip()
    cam_id = _lookup_camera_id(cam)
    now_str = _now_iso()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    session_id = f"SES-{stamp}-{uuid.uuid4().hex[:4].upper()}"

    q(
        """INSERT INTO scan_sessions(
            session_id, camera, camera_id, start_time, status, created_at
        ) VALUES(?,?,?,?, 'active', ?)""",
        (session_id, cam, cam_id, now_str, now_str),
    )

    session = {
        "session_id": session_id,
        "camera": cam,
        "camera_id": cam_id,
        "start_time": now_str,
        "start_ts": time.time(),
        "total_frames": 0,
        "last_session_flush": time.time(),
        "entries": {},  # report_key -> dict
    }
    with _LOCK:
        _ACTIVE[session_id] = session

    return {
        "session_id": session_id,
        "camera": cam,
        "camera_id": cam_id,
        "start_time": now_str,
        "status": "active",
    }


def _merge_entry_into(session: dict, src_key: str, dst_entry: dict):
    src = session["entries"].pop(src_key, None)
    if not src:
        return
    # Merge PPE observation counts
    for k, _ in ALL_PPE:
        dst_entry["ppe_counts"][k]["detected"] += src["ppe_counts"][k]["detected"]
        dst_entry["ppe_counts"][k]["not_detected"] += src["ppe_counts"][k]["not_detected"]
    for v in src["violations"]:
        if v not in dst_entry["violations"]:
            dst_entry["violations"].append(v)
    dst_entry["frames_detected"] += src["frames_detected"]
    if src["first_detected_time"] < dst_entry["first_detected_time"]:
        dst_entry["first_detected_time"] = src["first_detected_time"]
    if src["last_detected_time"] > dst_entry["last_detected_time"]:
        dst_entry["last_detected_time"] = src["last_detected_time"]
    if not dst_entry.get("snapshot_image") and src.get("snapshot_image"):
        dst_entry["snapshot_image"] = src["snapshot_image"]
    # Remove the merged temporary Unknown row from SQLite
    q(
        "DELETE FROM session_employee_reports WHERE session_id=? AND report_key=?",
        (session["session_id"], src_key),
    )


def _save_snapshot(img, box) -> str:
    snap_name = f"session_{uuid.uuid4().hex}.jpg"
    crop = crop_person(img, box, pad=0.14)
    cv2.imwrite(str(ROOT / "outputs" / snap_name), crop)
    return snap_name


def update_session(session_id: str, img, people_analyzed: list, camera: str = "lab") -> list:
    if not session_id:
        return []

    with _LOCK:
        session = _ACTIVE.get(session_id)
        if session is None:
            # Recover if backend restarted or session was created just before WS
            rows = q("SELECT * FROM scan_sessions WHERE session_id=? AND status='active'", (session_id,))
            if not rows:
                return []
            r = rows[0]
            session = {
                "session_id": session_id,
                "camera": r["camera"],
                "camera_id": r["camera_id"],
                "start_time": r["start_time"],
                "start_ts": _parse_iso(r["start_time"]),
                "total_frames": int(r.get("total_frames") or 0),
                "last_session_flush": time.time(),
                "entries": {},
            }
            _ACTIVE[session_id] = session

        session["total_frames"] += 1
        now_str = _now_iso()
        now_ts = time.time()

        # Assign concurrent unknown slots (1..K) so one unverified person NEVER spawns duplicates
        verified_in_frame = []
        unknown_in_frame = []
        for p in people_analyzed:
            face = p.get("face")
            if face and face.get("identification_status") == "Verified Match" and face.get("employee_id"):
                verified_in_frame.append(p)
            else:
                unknown_in_frame.append(p)

        # Smart merge: if a verified employee appears and no unmatched person is currently
        # occupying UNK:1 (or fewer unknowns than before), fold UNK:1 into the verified employee
        # so initial frames where the face was turned away don't leave a duplicate Unknown card.
        touched_keys = []
        for p in verified_in_frame:
            face = p["face"]
            emp_id = face["employee_id"]
            rkey = f"EMP:{emp_id}"
            conf = float(face.get("match_confidence") or 0.0)
            sim = face.get("similarity_score")
            is_new = rkey not in session["entries"]

            if is_new:
                snap = _save_snapshot(img, p["box"])
                entry = {
                    "report_key": rkey,
                    "employee_id": emp_id,
                    "employee_name": face["employee_name"] or emp_id,
                    "job_role": face["job_role"] or "Unknown",
                    "department": face["department"] or "Unknown",
                    "snapshot_image": snap,
                    "identification_status": "Verified Match",
                    "best_match_confidence": conf,
                    "best_similarity_score": sim,
                    "first_detected_time": now_str,
                    "last_detected_time": now_str,
                    "duration_seconds": 0.0,
                    "frames_detected": 0,
                    "ppe_counts": _new_ppe_counts(),
                    "violations": [],
                    "manual_verified": 0,
                    "last_snap_ts": now_ts,
                    "last_flush_ts": 0.0,
                }
                session["entries"][rkey] = entry
            else:
                entry = session["entries"][rkey]
                if conf >= entry["best_match_confidence"]:
                    entry["best_match_confidence"] = conf
                    entry["best_similarity_score"] = sim
                    if (now_ts - entry.get("last_snap_ts", 0)) >= 4.0:
                        entry["snapshot_image"] = _save_snapshot(img, p["box"])
                        entry["last_snap_ts"] = now_ts
                entry["identification_status"] = "Verified Match"

            # Merge stray single-person UNK:1 slot into this newly verified employee
            if not unknown_in_frame and "UNK:1" in session["entries"] and len(verified_in_frame) == 1:
                _merge_entry_into(session, "UNK:1", entry)

            _accumulate_ppe(entry, p, now_str)
            touched_keys.append((rkey, is_new))

        for slot_idx, p in enumerate(unknown_in_frame, start=1):
            # If we already have a verified employee in the session and this single person
            # briefly turned away / hid their face, attach this frame to the most recently
            # seen verified employee ONLY when there is exactly 1 verified employee in session
            # and NO second person in the frame.
            emp_keys = [k for k in session["entries"] if k.startswith("EMP:")]
            face = p.get("face")
            is_uncertain = bool(face and face.get("identification_status") == "Uncertain Match")
            if (
                len(emp_keys) == 1
                and len(unknown_in_frame) == 1
                and len(verified_in_frame) == 0
                and "UNK:1" not in session["entries"]
            ):
                # Same single worker temporarily turned face away -> keep updating their single report!
                entry = session["entries"][emp_keys[0]]
                _accumulate_ppe(entry, p, now_str)
                touched_keys.append((emp_keys[0], False))
                continue

            rkey = f"UNK:{slot_idx}"
            is_new = rkey not in session["entries"]
            conf = float(face.get("match_confidence") or 0.0) if face else 0.0
            sim = face.get("similarity_score") if face else None

            if is_new:
                snap = _save_snapshot(img, p["box"])
                entry = {
                    "report_key": rkey,
                    "employee_id": None,
                    "employee_name": "Unknown Person",
                    "job_role": "Unknown",
                    "department": "Unknown",
                    "snapshot_image": snap,
                    "identification_status": "Uncertain Match" if is_uncertain else "Unknown Person",
                    "best_match_confidence": conf,
                    "best_similarity_score": sim,
                    "first_detected_time": now_str,
                    "last_detected_time": now_str,
                    "duration_seconds": 0.0,
                    "frames_detected": 0,
                    "ppe_counts": _new_ppe_counts(),
                    "violations": [],
                    "manual_verified": 0,
                    "last_snap_ts": now_ts,
                    "last_flush_ts": 0.0,
                }
                session["entries"][rkey] = entry
            else:
                entry = session["entries"][rkey]
                if conf > entry["best_match_confidence"]:
                    entry["best_match_confidence"] = conf
                    entry["best_similarity_score"] = sim
                if is_uncertain and entry["identification_status"] != "Verified Match":
                    entry["identification_status"] = "Uncertain Match"
                if (now_ts - entry.get("last_snap_ts", 0)) >= 6.0:
                    entry["snapshot_image"] = _save_snapshot(img, p["box"])
                    entry["last_snap_ts"] = now_ts

            _accumulate_ppe(entry, p, now_str)
            touched_keys.append((rkey, is_new))

        # Persist changed entries to SQLite (throttled every 1.2s per entry, immediate for new rows)
        for rkey, is_new in touched_keys:
            entry = session["entries"].get(rkey)
            if not entry:
                continue
            if is_new or (now_ts - entry.get("last_flush_ts", 0.0)) >= 1.2:
                _persist_entry(session, entry)

        if (now_ts - session["last_session_flush"]) >= 2.0:
            _update_session_counts(session, finalize=False)
            session["last_session_flush"] = now_ts

        return [_serialize_live_entry(session, e) for e in session["entries"].values()]


def _accumulate_ppe(entry: dict, p: dict, now_str: str):
    entry["last_detected_time"] = now_str
    entry["frames_detected"] += 1
    for key, _ in ALL_PPE:
        val = str(p.get(f"{key}_status") or "Unknown")
        if val == "Detected":
            entry["ppe_counts"][key]["detected"] += 1
        elif val == "Not Detected":
            entry["ppe_counts"][key]["not_detected"] += 1
    for v in p.get("violations") or []:
        if v not in entry["violations"]:
            entry["violations"].append(v)


def _update_session_counts(session: dict, finalize: bool = False):
    now_str = _now_iso()
    dur = max(0.0, time.time() - session.get("start_ts", _parse_iso(session["start_time"])))
    emp_count = 0
    unk_count = 0
    comp = 0
    non_comp = 0
    unver = 0

    for entry in session["entries"].values():
        s = _compute_report_summary(entry)
        if entry["employee_id"]:
            emp_count += 1
        else:
            unk_count += 1
        if s["compliance_status"] == "COMPLIANT":
            comp += 1
        elif s["compliance_status"] == "NON-COMPLIANT":
            non_comp += 1
        else:
            unver += 1

    if finalize:
        q(
            """UPDATE scan_sessions SET
                end_time=?, duration_seconds=?, status='completed',
                total_frames=?, total_employees=?, total_unknown=?,
                compliant_count=?, non_compliant_count=?, unverified_count=?
               WHERE session_id=?""",
            (
                now_str,
                round(dur, 1),
                session["total_frames"],
                emp_count,
                unk_count,
                comp,
                non_comp,
                unver,
                session["session_id"],
            ),
        )
    else:
        q(
            """UPDATE scan_sessions SET
                duration_seconds=?, total_frames=?, total_employees=?, total_unknown=?,
                compliant_count=?, non_compliant_count=?, unverified_count=?
               WHERE session_id=?""",
            (
                round(dur, 1),
                session["total_frames"],
                emp_count,
                unk_count,
                comp,
                non_comp,
                unver,
                session["session_id"],
            ),
        )


def stop_session(session_id: str) -> dict | None:
    if not session_id:
        return None
    with _LOCK:
        session = _ACTIVE.pop(session_id, None)
        if session is not None:
            for entry in session["entries"].values():
                _persist_entry(session, entry)
            _update_session_counts(session, finalize=True)
        else:
            rows = q("SELECT * FROM scan_sessions WHERE session_id=?", (session_id,))
            if not rows:
                return None
            r = rows[0]
            if r["status"] == "active":
                now_str = _now_iso()
                dur = max(0.0, _parse_iso(now_str) - _parse_iso(r["start_time"]))
                q(
                    "UPDATE scan_sessions SET end_time=?, duration_seconds=?, status='completed' WHERE session_id=?",
                    (now_str, round(dur, 1), session_id),
                )
    return get_session_detail(session_id)


def get_session_detail(session_id: str) -> dict | None:
    rows = q("SELECT * FROM scan_sessions WHERE session_id=?", (session_id,))
    if not rows:
        return None
    sess = rows[0]
    emp_photo_set = {
        e["employee_id"]
        for e in q("SELECT employee_id FROM employees WHERE photo_filename IS NOT NULL AND photo_filename != ''")
    }
    report_rows = q(
        """SELECT r.*, s.start_time AS scan_start_time, s.end_time AS scan_end_time,
                  s.status AS session_status
           FROM session_employee_reports r
           JOIN scan_sessions s ON s.session_id = r.session_id
           WHERE r.session_id=?
           ORDER BY (r.employee_id IS NULL) ASC, r.last_detected_time DESC""",
        (session_id,),
    )
    return {
        "session": sess,
        "reports": [_format_report_row(r, emp_photo_set) for r in report_rows],
    }


def list_sessions(date: str = "", camera: str = "", status: str = "", limit: int = 100) -> list:
    clauses = []
    params = []
    if date.strip():
        clauses.append("start_time LIKE ?")
        params.append(f"{date.strip()}%")
    if camera.strip():
        clauses.append("LOWER(camera)=?")
        params.append(camera.strip().lower())
    if status.strip():
        clauses.append("LOWER(status)=?")
        params.append(status.strip().lower())
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return q(
        f"SELECT * FROM scan_sessions {where} ORDER BY start_time DESC LIMIT ?",
        (*params, max(1, min(limit, 500))),
    )


def list_reports(
    search: str = "",
    date: str = "",
    status: str = "",
    session_id: str = "",
    camera: str = "",
    limit: int = 200,
) -> dict:
    clauses = []
    params = []
    if search.strip():
        like = f"%{search.strip().lower()}%"
        clauses.append(
            "(LOWER(COALESCE(r.employee_name,'')) LIKE ? OR LOWER(COALESCE(r.employee_id,'')) LIKE ? OR LOWER(COALESCE(r.department,'')) LIKE ?)"
        )
        params.extend([like, like, like])
    if date.strip():
        clauses.append("(r.first_detected_time LIKE ? OR s.start_time LIKE ?)")
        params.extend([f"{date.strip()}%", f"{date.strip()}%"])
    if status.strip():
        clauses.append("UPPER(r.compliance_status)=?")
        params.append(status.strip().upper())
    if session_id.strip():
        clauses.append("r.session_id=?")
        params.append(session_id.strip())
    if camera.strip():
        clauses.append("LOWER(r.camera)=?")
        params.append(camera.strip().lower())

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    emp_photo_set = {
        e["employee_id"]
        for e in q("SELECT employee_id FROM employees WHERE photo_filename IS NOT NULL AND photo_filename != ''")
    }
    rows = q(
        f"""SELECT r.*, s.start_time AS scan_start_time, s.end_time AS scan_end_time,
                   s.status AS session_status
            FROM session_employee_reports r
            JOIN scan_sessions s ON s.session_id = r.session_id
            {where}
            ORDER BY s.start_time DESC, (r.employee_id IS NULL) ASC, r.last_detected_time DESC
            LIMIT ?""",
        (*params, max(1, min(limit, 500))),
    )
    items = [_format_report_row(r, emp_photo_set) for r in rows]

    all_sessions = list_sessions(limit=100)
    cameras = sorted({s["camera"] for s in all_sessions if s.get("camera")})
    dates = sorted({(s["start_time"] or "")[:10] for s in all_sessions if s.get("start_time")}, reverse=True)

    return {
        "reports": items,
        "sessions": all_sessions,
        "summary": {
            "total_reports": len(items),
            "identified_reports": sum(1 for x in items if x["is_identified"]),
            "unknown_reports": sum(1 for x in items if not x["is_identified"]),
            "compliant": sum(1 for x in items if x["compliance_status"] == "COMPLIANT"),
            "non_compliant": sum(1 for x in items if x["compliance_status"] == "NON-COMPLIANT"),
            "unverified": sum(1 for x in items if x["compliance_status"] == "UNVERIFIED"),
        },
        "filters": {
            "cameras": cameras,
            "dates": dates,
        },
    }


def manual_verify_report(report_id: int, employee_id: str) -> dict:
    rows = q("SELECT * FROM session_employee_reports WHERE id=?", (report_id,))
    if not rows:
        return {"error": "Report not found", "code": 404}
    target = rows[0]

    emp_id = employee_id.strip().upper()
    emp_rows = q("SELECT * FROM employees WHERE employee_id=?", (emp_id,))
    if not emp_rows:
        return {"error": f"Employee '{emp_id}' not found", "code": 404}
    emp = emp_rows[0]

    sid = target["session_id"]
    new_key = f"EMP:{emp_id}"
    now_str = _now_iso()

    existing_same = q(
        "SELECT * FROM session_employee_reports WHERE session_id=? AND report_key=? AND id != ?",
        (sid, new_key, report_id),
    )

    if existing_same:
        # Merge into the existing employee row in the same session to prevent duplicates
        dst = existing_same[0]
        dst_counts = _safe_json(dst["ppe_counts_json"], _new_ppe_counts())
        src_counts = _safe_json(target["ppe_counts_json"], _new_ppe_counts())
        for k, _ in ALL_PPE:
            dst_counts.setdefault(k, {"detected": 0, "not_detected": 0})
            dst_counts[k]["detected"] += int((src_counts.get(k) or {}).get("detected", 0))
            dst_counts[k]["not_detected"] += int((src_counts.get(k) or {}).get("not_detected", 0))

        merged_violations = list(_safe_json(dst["violations_json"], []))
        for v in _safe_json(target["violations_json"], []):
            if v not in merged_violations:
                merged_violations.append(v)

        first_t = min(dst["first_detected_time"], target["first_detected_time"])
        last_t = max(dst["last_detected_time"], target["last_detected_time"])
        dur = max(0.0, _parse_iso(last_t) - _parse_iso(first_t))
        entry = {"ppe_counts": dst_counts, "violations": merged_violations}
        summary = _compute_report_summary(entry)

        q(
            """UPDATE session_employee_reports SET
                first_detected_time=?, last_detected_time=?, duration_seconds=?,
                frames_detected=?, helmet_status=?, vest_status=?, gloves_status=?,
                boots_status=?, goggles_status=?, ppe_counts_json=?,
                missing_equipment_json=?, violations_json=?, total_violations=?,
                compliance_status=?, manual_verified=1, updated_at=?
               WHERE id=?""",
            (
                first_t, last_t, round(dur, 1),
                int(dst["frames_detected"]) + int(target["frames_detected"]),
                summary["helmet_status"], summary["vest_status"], summary["gloves_status"],
                summary["boots_status"], summary["goggles_status"],
                json.dumps(dst_counts), json.dumps(summary["missing_equipment"]),
                json.dumps(summary["violations"]), summary["total_violations"],
                summary["compliance_status"], now_str, dst["id"],
            ),
        )
        q("DELETE FROM session_employee_reports WHERE id=?", (report_id,))
        final_id = dst["id"]
    else:
        q(
            """UPDATE session_employee_reports SET
                report_key=?, employee_id=?, employee_name=?, job_role=?, department=?,
                identification_status='Manually Verified', manual_verified=1, updated_at=?
               WHERE id=?""",
            (
                new_key,
                emp_id,
                emp["full_name"],
                emp["job_role"] or "Unknown",
                emp["department"] or "Unknown",
                now_str,
                report_id,
            ),
        )
        final_id = report_id

    # Recalculate session summary counts
    all_rep = q("SELECT employee_id, compliance_status FROM session_employee_reports WHERE session_id=?", (sid,))
    q(
        """UPDATE scan_sessions SET
            total_employees=?, total_unknown=?,
            compliant_count=?, non_compliant_count=?, unverified_count=?
           WHERE session_id=?""",
        (
            sum(1 for r in all_rep if r["employee_id"]),
            sum(1 for r in all_rep if not r["employee_id"]),
            sum(1 for r in all_rep if r["compliance_status"] == "COMPLIANT"),
            sum(1 for r in all_rep if r["compliance_status"] == "NON-COMPLIANT"),
            sum(1 for r in all_rep if r["compliance_status"] == "UNVERIFIED"),
            sid,
        ),
    )

    updated = q(
        """SELECT r.*, s.start_time AS scan_start_time, s.end_time AS scan_end_time,
                  s.status AS session_status
           FROM session_employee_reports r
           JOIN scan_sessions s ON s.session_id = r.session_id
           WHERE r.id=?""",
        (final_id,),
    )[0]
    return {"success": True, "report": _format_report_row(updated)}
