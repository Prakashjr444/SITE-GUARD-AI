import json, re, time, uuid, cv2
from datetime import datetime
from database import q, ROOT
from detection import annotate, analyze_people, apply_visibility_checks, crop_person
import face_engine

last = {}
last_person = {}
tracks = {}
track_seq = {}

VIOLATION_TO_ITEM = {
    "no-helmet": "Helmet",
    "no-hardhat": "Helmet",
    "no-hard-hat": "Helmet",
    "no-vest": "Safety Vest",
    "no-safety-vest": "Safety Vest",
    "no-glove": "Gloves",
    "no-gloves": "Gloves",
    "no-boot": "Safety Shoes",
    "no-boots": "Safety Shoes",
    "no-safety-boot": "Safety Shoes",
    "no-safety-boots": "Safety Shoes",
    "no-shoe": "Safety Shoes",
    "no-shoes": "Safety Shoes",
    "no-safety-shoes": "Safety Shoes",
    "no-goggle": "Goggles",
    "no-goggles": "Goggles",
    "no-glasses": "Goggles",
    "restricted-zone": "Restricted Zone",
}


def _violation_item(label):
    norm = (label or "").lower().replace("_", "-").replace(" ", "-").strip()
    return VIOLATION_TO_ITEM.get(norm, norm.replace("-", " ").title())


def now():
    return datetime.now().isoformat(timespec="seconds")


def _cam_slug(camera):
    s = re.sub(r"[^A-Za-z0-9]+", "", (camera or "CAM").upper())
    return (s or "CAM")[:8]


def _box_iou(a, b):
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    aa = max(1.0, (a[2] - a[0]) * (a[3] - a[1]))
    ab = max(1.0, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / (aa + ab - inter)


def _assign_track_id(camera, box):
    """Non-biometric spatial IoU/proximity tracker per camera.
    Never uses facial recognition or biometric identity."""
    ts = time.time()
    cam_key = (camera or "camera").strip().lower()
    active = tracks.setdefault(cam_key, [])
    # Prune stale tracks older than 12s
    active[:] = [t for t in active if ts - t["seen"] < 12.0]

    best = None
    best_score = 0.0
    cx, cy = (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0
    bw, bh = max(1.0, box[2] - box[0]), max(1.0, box[3] - box[1])

    for t in active:
        iou = _box_iou(box, t["box"])
        tcx, tcy = (t["box"][0] + t["box"][2]) / 2.0, (t["box"][1] + t["box"][3]) / 2.0
        dist = ((cx - tcx) ** 2 + (cy - tcy) ** 2) ** 0.5
        norm_dist = dist / max(bw, bh, 1.0)
        score = iou if iou >= 0.2 else (0.25 if norm_dist < 0.75 else 0.0)
        if score > best_score:
            best_score = score
            best = t

    if best is not None:
        best["box"] = box
        best["seen"] = ts
        return best["person_id"]

    next_n = track_seq.get(cam_key, 0) + 1
    track_seq[cam_key] = next_n
    pid = f"TRK-{_cam_slug(camera)}-{next_n:03d}"
    active.append({"person_id": pid, "box": box, "seen": ts})
    return pid


def _lookup_person(person_id):
    if not person_id:
        return "Unknown", "Unknown"
    rows = q(
        "SELECT name, role FROM persons WHERE person_id=?",
        (person_id,),
    )
    if rows:
        return rows[0]["name"] or "Unknown", rows[0]["role"] or "Unknown"
    return "Unknown", "Unknown"


def _lookup_camera_id(camera):
    if not camera:
        return None
    rows = q(
        "SELECT id FROM cameras WHERE LOWER(TRIM(name))=?",
        (camera.strip().lower(),),
    )
    return rows[0]["id"] if rows else None


def identify_people_in_frame(img, dets, threshold=None):
    """Run YOLOv8 person+PPE association together with the separate YuNet+SFace
    face-matching engine and anatomical region visibility checks."""
    people = analyze_people(img, dets)
    face_results = []
    if people:
        try:
            face_results = face_engine.match_faces_in_frame(img, threshold=threshold)
            face_engine.attach_faces_to_people(people, face_results)
        except Exception:
            for p in people:
                p["face"] = None
        apply_visibility_checks(img, people)
    return people, face_results


def record(img, dets, camera, cooldown=15, person_cooldown=None, person_id="", is_upload=False, people_analyzed=None, face_threshold=None, record_people=True):
    bad = [d for d in dets if d["severity"] == "danger"]
    timestamp = now()
    q(
        "INSERT INTO scans(time,camera,people,violations) VALUES(?,?,?,?)",
        (timestamp, camera, sum(d["label"].lower() == "person" for d in dets), len(bad)),
    )

    for d in bad:
        key = (camera, d["label"])
        if time.time() - last.get(key, 0) < cooldown:
            continue
        last[key] = time.time()
        name = f"{uuid.uuid4().hex}.jpg"
        cv2.imwrite(str(ROOT / "outputs" / name), annotate(img.copy(), dets))
        q(
            "INSERT INTO incidents(time,camera,label,conf,image) VALUES(?,?,?,?,?)",
            (timestamp, camera, d["label"], d["conf"], name),
        )

    if not record_people:
        return []

    # Use pre-analyzed people+faces if already computed (e.g., from /ws live frame)
    if people_analyzed is not None:
        people = people_analyzed
    else:
        people, _ = identify_people_in_frame(img, dets, threshold=face_threshold)

    if not people:
        return []

    cam_id = _lookup_camera_id(camera)
    effective_cd = 0 if is_upload else (min(max(5, cooldown), 12) if person_cooldown is None else person_cooldown)
    thr_used = float(face_threshold if face_threshold is not None else face_engine.get_threshold())
    saved = []

    for idx, p in enumerate(people):
        face = p.get("face")
        verified_emp = None
        if face and face.get("identification_status") == "Verified Match" and face.get("employee_id"):
            verified_emp = face
            assigned_id = face["employee_id"]
            emp_id = face["employee_id"]
            pname = face["employee_name"] or "Unknown Person"
            prole = face["job_role"] or "Unknown"
            pdept = face["department"] or "Unknown"
            emp_status = face.get("employee_status") or "active"
            work_area = face.get("assigned_work_area") or ""
            id_status = "Verified Match"
            match_conf = float(face.get("match_confidence") or 0.0)
            sim_score = face.get("similarity_score")
            cand_emp_id = emp_id
            face_box = face.get("face_box") or []
            state_key = (camera, f"EMP:{emp_id}")
        else:
            emp_id = None
            if person_id and len(people) == 1:
                assigned_id = person_id.strip()
            elif is_upload:
                assigned_id = f"IMG-{uuid.uuid4().hex[:6].upper()}"
            else:
                assigned_id = _assign_track_id(camera, p["box"])

            # Check manual authorized registry mapping (non-biometric fallback)
            reg_name, reg_role = _lookup_person(assigned_id)
            pname = reg_name if reg_name != "Unknown" else "Unknown Person"
            prole = reg_role
            pdept = "Unknown"
            emp_status = None
            work_area = ""
            if face and face.get("identification_status") == "Uncertain Match":
                id_status = "Uncertain Match"
                match_conf = float(face.get("match_confidence") or 0.0)
                sim_score = face.get("similarity_score")
                cand_emp_id = face.get("candidate_employee_id")
                face_box = face.get("face_box") or []
            else:
                id_status = "Unknown Person"
                match_conf = float(face.get("match_confidence") or 0.0) if face else None
                sim_score = face.get("similarity_score") if face else None
                cand_emp_id = None
                face_box = (face.get("face_box") or []) if face else []
            state_key = (camera, assigned_id)

        sig = (p["compliance_status"], tuple(sorted(p["violations"])), id_status, emp_id)
        prev = last_person.get(state_key)
        ts = time.time()

        if (
            not is_upload
            and prev is not None
            and prev["sig"] == sig
            and (ts - prev["ts"]) < effective_cd
        ):
            continue

        last_person[state_key] = {"ts": ts, "sig": sig}

        snap_name = f"person_{uuid.uuid4().hex}.jpg"
        crop = crop_person(img, p["box"], pad=0.14)
        cv2.imwrite(str(ROOT / "outputs" / snap_name), crop)

        row_id = q(
            """INSERT INTO person_detections(
                person_id, employee_id, person_name, role, department,
                camera, camera_id, time, image,
                helmet_status, vest_status, gloves_status, boots_status, goggles_status,
                other_ppe_json, compliance_status, violations_json, confidence, box_json,
                identification_status, match_confidence, similarity_score,
                manual_verified, face_box_json, employee_status, assigned_work_area
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                assigned_id,
                emp_id,
                pname,
                prole,
                pdept,
                camera,
                cam_id,
                timestamp,
                snap_name,
                p["helmet_status"],
                p["vest_status"],
                p["gloves_status"],
                p["boots_status"],
                p["goggles_status"],
                json.dumps(p["other_ppe"]),
                p["compliance_status"],
                json.dumps(p["violations"]),
                float(p["confidence"]),
                json.dumps(p["box"]),
                id_status,
                match_conf,
                sim_score,
                0,
                json.dumps(face_box),
                emp_status,
                work_area,
            ),
        )

        # Record linked employee identification event
        q(
            """INSERT INTO employee_identifications(
                employee_id, candidate_employee_id, person_detection_id,
                camera, camera_id, time, identification_status,
                similarity_score, match_confidence, threshold_used,
                manual_verified, snapshot_image
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                emp_id,
                cand_emp_id,
                row_id,
                camera,
                cam_id,
                timestamp,
                id_status,
                sim_score,
                match_conf,
                thr_used,
                0,
                snap_name,
            ),
        )

        # Record normalized PPE violations linked to this person detection & employee
        for v_label in p["violations"]:
            q(
                """INSERT OR IGNORE INTO ppe_violations(
                    person_detection_id, employee_id, camera, time,
                    violation_label, missing_equipment, confidence
                ) VALUES(?,?,?,?,?,?,?)""",
                (
                    row_id,
                    emp_id,
                    camera,
                    timestamp,
                    v_label,
                    _violation_item(v_label),
                    float(p["confidence"]),
                ),
            )

        saved.append({
            "id": row_id,
            "person_id": assigned_id,
            "employee_id": emp_id,
            "person_name": pname,
            "role": prole,
            "department": pdept,
            "employee_status": emp_status,
            "assigned_work_area": work_area,
            "identification_status": id_status,
            "match_confidence": match_conf,
            "similarity_score": sim_score,
            "face_box": face_box,
            "camera": camera,
            "camera_id": cam_id,
            "time": timestamp,
            "image": snap_name,
            "helmet_status": p["helmet_status"],
            "vest_status": p["vest_status"],
            "gloves_status": p["gloves_status"],
            "boots_status": p["boots_status"],
            "goggles_status": p["goggles_status"],
            "other_ppe": p["other_ppe"],
            "compliance_status": p["compliance_status"],
            "violations": p["violations"],
            "confidence": float(p["confidence"]),
        })

    return saved
