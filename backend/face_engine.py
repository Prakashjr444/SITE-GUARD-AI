import os
import threading
import cv2
import numpy as np

from database import ROOT, q

WEIGHTS_DIR = ROOT / "weights"
SECRETS_DIR = ROOT / ".secrets"
KEY_FILE = SECRETS_DIR / "biometric.key"
PROTECTED_PHOTOS_DIR = ROOT / "protected_media" / "employees"

YUNET_FILE = WEIGHTS_DIR / "face_detection_yunet_2023mar.onnx"
SFACE_FILE = WEIGHTS_DIR / "face_recognition_sface_2021dec.onnx"
MODEL_NAME = "opencv_yunet_2023mar+sface_2021dec"

DEFAULT_THRESHOLD = 0.38
MIN_FACE_SIZE = 44
MIN_BLUR_VARIANCE = 25.0

_LOCK = threading.Lock()
_DETECTOR = None
_RECOGNIZER = None
_LOAD_ERROR = ""
_TEMPLATE_CACHE = None  # list of dicts: {employee_id, full_name, job_role, department, status, assigned_work_area, assigned_camera, photo_filename, embedding}


def _get_fernet():
    try:
        from cryptography.fernet import Fernet
    except ImportError as exc:
        raise RuntimeError(
            "cryptography package is required for encrypting facial templates. "
            "Run: pip install cryptography"
        ) from exc

    env_key = os.environ.get("SITEGUARD_BIOMETRIC_KEY", "").strip()
    if env_key:
        return Fernet(env_key.encode("utf-8"))

    SECRETS_DIR.mkdir(parents=True, exist_ok=True)
    if KEY_FILE.exists():
        key = KEY_FILE.read_bytes().strip()
    else:
        key = Fernet.generate_key()
        KEY_FILE.write_bytes(key)
    return Fernet(key)


def encrypt_embedding(embedding: np.ndarray) -> bytes:
    arr = np.asarray(embedding, dtype=np.float32).reshape(-1)
    fernet = _get_fernet()
    return fernet.encrypt(arr.tobytes())


def decrypt_embedding(blob: bytes) -> np.ndarray:
    fernet = _get_fernet()
    raw = fernet.decrypt(bytes(blob))
    return np.frombuffer(raw, dtype=np.float32).copy()


def _ensure_models():
    global _DETECTOR, _RECOGNIZER, _LOAD_ERROR
    if _DETECTOR is not None and _RECOGNIZER is not None:
        return True
    if not YUNET_FILE.exists() or not SFACE_FILE.exists():
        missing = []
        if not YUNET_FILE.exists():
            missing.append(YUNET_FILE.name)
        if not SFACE_FILE.exists():
            missing.append(SFACE_FILE.name)
        _LOAD_ERROR = f"Missing face model files in backend/weights: {', '.join(missing)}"
        return False
    try:
        _DETECTOR = cv2.FaceDetectorYN.create(
            str(YUNET_FILE),
            "",
            (320, 320),
            score_threshold=0.65,
            nms_threshold=0.3,
            top_k=50,
        )
        _RECOGNIZER = cv2.FaceRecognizerSF.create(str(SFACE_FILE), "")
        _LOAD_ERROR = ""
        return True
    except Exception as exc:
        _LOAD_ERROR = f"Failed to initialize face matching models: {exc}"
        return False


def engine_status() -> dict:
    ready = False
    with _LOCK:
        ready = _ensure_models()
    crypto_ok = True
    try:
        _get_fernet()
    except Exception:
        crypto_ok = False
    return {
        "ready": bool(ready and crypto_ok),
        "models_loaded": ready,
        "encryption_ready": crypto_ok,
        "model_name": MODEL_NAME,
        "yunet_present": YUNET_FILE.exists(),
        "sface_present": SFACE_FILE.exists(),
        "error": _LOAD_ERROR or ("" if crypto_ok else "Install cryptography package for template encryption"),
        "threshold": get_threshold(),
    }


def get_threshold() -> float:
    rows = q("SELECT value FROM app_settings WHERE key='face_match_threshold'")
    if rows:
        try:
            v = float(rows[0]["value"])
            return max(0.20, min(0.85, v))
        except ValueError:
            pass
    return DEFAULT_THRESHOLD


def invalidate_template_cache():
    global _TEMPLATE_CACHE
    with _LOCK:
        _TEMPLATE_CACHE = None


def _load_consented_templates() -> list:
    global _TEMPLATE_CACHE
    if _TEMPLATE_CACHE is not None:
        return _TEMPLATE_CACHE

    rows = q(
        """SELECT
             t.employee_id,
             t.encrypted_embedding,
             e.full_name,
             e.job_role,
             e.department,
             e.status,
             e.assigned_work_area,
             e.assigned_camera,
             e.photo_filename
           FROM employee_face_templates t
           JOIN employees e ON e.employee_id = t.employee_id
           WHERE e.consent_status = 'granted' AND e.status = 'active'"""
    )
    loaded = []
    for r in rows:
        try:
            emb = decrypt_embedding(r["encrypted_embedding"])
            loaded.append({
                "employee_id": r["employee_id"],
                "full_name": r["full_name"] or "Unknown Person",
                "job_role": r["job_role"] or "Unknown",
                "department": r["department"] or "Unknown",
                "status": r["status"] or "active",
                "assigned_work_area": r["assigned_work_area"] or "",
                "assigned_camera": r["assigned_camera"] or "",
                "photo_filename": r["photo_filename"] or "",
                "embedding": emb,
            })
        except Exception:
            continue
    _TEMPLATE_CACHE = loaded
    return _TEMPLATE_CACHE


def _sharpness(gray_crop: np.ndarray) -> float:
    if gray_crop.size == 0:
        return 0.0
    return float(cv2.Laplacian(gray_crop, cv2.CV_64F).var())


def detect_faces(img: np.ndarray, score_threshold: float = 0.65) -> list:
    """Detect visible faces using YuNet (NOT YOLOv8).
    Returns list of dicts with bbox, raw row (for SFace alignment), score."""
    if img is None or img.size == 0:
        return []
    h, w = img.shape[:2]
    with _LOCK:
        if not _ensure_models():
            return []
        _DETECTOR.setScoreThreshold(float(score_threshold))
        _DETECTOR.setInputSize((w, h))
        _, faces = _DETECTOR.detect(img)

    if faces is None or len(faces) == 0:
        return []

    out = []
    for f in faces:
        x, y, fw, fh = float(f[0]), float(f[1]), float(f[2]), float(f[3])
        x1 = max(0.0, x)
        y1 = max(0.0, y)
        x2 = min(float(w), x + fw)
        y2 = min(float(h), y + fh)
        score = float(f[-1])
        out.append({
            "box": [x1, y1, x2, y2],
            "width": x2 - x1,
            "height": y2 - y1,
            "score": score,
            "raw": f,
        })
    out.sort(key=lambda d: d["width"] * d["height"], reverse=True)
    return out


def extract_registration_template(img: np.ndarray) -> dict:
    """Validate an employee registration photograph and generate a facial embedding.
    Rejects images with no usable face, multiple prominent faces, or excessive blur."""
    if img is None or img.size == 0:
        raise ValueError("Uploaded photo could not be read.")

    with _LOCK:
        if not _ensure_models():
            raise RuntimeError(_LOAD_ERROR or "Face matching models are not available.")

    faces = detect_faces(img, score_threshold=0.70)
    if not faces:
        # Retry slightly lower threshold to give more helpful error feedback
        weak = detect_faces(img, score_threshold=0.50)
        if weak:
            raise ValueError(
                "Face detected with low confidence. Please upload a clearer, front-facing, well-lit employee photo."
            )
        raise ValueError(
            "No usable face detected in the uploaded photo. Please upload a clear front-facing photograph."
        )

    # Reject ambiguous group photos (second face at least 40% area of primary face)
    primary = faces[0]
    if len(faces) > 1:
        primary_area = max(1.0, primary["width"] * primary["height"])
        second_area = faces[1]["width"] * faces[1]["height"]
        if second_area / primary_area >= 0.40:
            raise ValueError(
                "Multiple faces detected in the photo. Please upload a photo containing only the registering employee."
            )

    if primary["width"] < MIN_FACE_SIZE or primary["height"] < MIN_FACE_SIZE:
        raise ValueError(
            f"Face is too small ({int(primary['width'])}x{int(primary['height'])} px). "
            "Please upload a closer, higher-resolution portrait."
        )

    x1, y1, x2, y2 = [int(v) for v in primary["box"]]
    crop = img[max(0, y1):max(1, y2), max(0, x1):max(1, x2)]
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.size else np.zeros((1, 1), dtype=np.uint8)
    sharp = _sharpness(gray)
    if sharp < MIN_BLUR_VARIANCE:
        raise ValueError(
            "The uploaded face photo appears too blurry for reliable matching. Please upload a sharper photo."
        )

    with _LOCK:
        aligned = _RECOGNIZER.alignCrop(img, primary["raw"])
        feat = _RECOGNIZER.feature(aligned)

    emb = np.asarray(feat, dtype=np.float32).reshape(-1)
    quality = min(1.0, (primary["score"] * 0.65) + min(0.35, sharp / 300.0))

    return {
        "embedding": emb,
        "quality_score": round(float(quality), 4),
        "face_box": [round(v, 1) for v in primary["box"]],
        "face_score": round(float(primary["score"]), 4),
        "sharpness": round(float(sharp), 2),
        "model_name": MODEL_NAME,
    }


def _similarity_to_confidence(sim: float, threshold: float) -> float:
    """Map SFace cosine similarity into a human-friendly 0..1 confidence score
    anchored cleanly around the configured match threshold."""
    if sim <= 0.0:
        return 0.0
    if sim < threshold:
        return round(float(max(0.0, (sim / max(threshold, 0.01)) * 0.69)), 4)
    # sim in [threshold .. 0.85] -> [0.70 .. 0.99]
    span = max(0.05, 0.85 - threshold)
    return round(float(min(0.99, 0.70 + ((sim - threshold) / span) * 0.29)), 4)


def match_faces_in_frame(img: np.ndarray, threshold: float | None = None) -> list:
    """Detect faces in a live frame, extract embeddings, and compare ONLY against
    consented, active employee templates. Never forces a low-confidence match."""
    if img is None or img.size == 0:
        return []

    thr = float(threshold if threshold is not None else get_threshold())
    uncertain_floor = max(0.22, thr - 0.08)

    with _LOCK:
        if not _ensure_models():
            return []
        templates = list(_load_consented_templates())

    faces = detect_faces(img, score_threshold=0.65)
    results = []

    for f in faces:
        if f["width"] < 32 or f["height"] < 32:
            continue

        best_match = None
        best_sim = -1.0

        if templates:
            with _LOCK:
                aligned = _RECOGNIZER.alignCrop(img, f["raw"])
                feat = _RECOGNIZER.feature(aligned)
                for tpl in templates:
                    tpl_vec = tpl["embedding"].reshape(1, -1)
                    sim = float(_RECOGNIZER.match(feat, tpl_vec, cv2.FaceRecognizerSF_FR_COSINE))
                    if sim > best_sim:
                        best_sim = sim
                        best_match = tpl

        conf = _similarity_to_confidence(best_sim, thr) if best_match is not None else 0.0

        if best_match is not None and best_sim >= thr:
            results.append({
                "face_box": [round(v, 1) for v in f["box"]],
                "face_score": round(f["score"], 4),
                "identification_status": "Verified Match",
                "employee_id": best_match["employee_id"],
                "employee_name": best_match["full_name"],
                "job_role": best_match["job_role"],
                "department": best_match["department"],
                "employee_status": best_match["status"],
                "assigned_work_area": best_match["assigned_work_area"],
                "assigned_camera": best_match["assigned_camera"],
                "photo_filename": best_match["photo_filename"],
                "candidate_employee_id": best_match["employee_id"],
                "similarity_score": round(best_sim, 4),
                "match_confidence": conf,
                "threshold_used": round(thr, 4),
            })
        elif best_match is not None and best_sim >= uncertain_floor:
            # Uncertain match: NEVER treat as verified identity; display as Unknown Person
            results.append({
                "face_box": [round(v, 1) for v in f["box"]],
                "face_score": round(f["score"], 4),
                "identification_status": "Uncertain Match",
                "employee_id": None,
                "employee_name": "Unknown Person",
                "job_role": "Unknown",
                "department": "Unknown",
                "employee_status": None,
                "assigned_work_area": "",
                "assigned_camera": "",
                "photo_filename": "",
                "candidate_employee_id": best_match["employee_id"],
                "similarity_score": round(best_sim, 4),
                "match_confidence": conf,
                "threshold_used": round(thr, 4),
            })
        else:
            results.append({
                "face_box": [round(v, 1) for v in f["box"]],
                "face_score": round(f["score"], 4),
                "identification_status": "Unknown Person",
                "employee_id": None,
                "employee_name": "Unknown Person",
                "job_role": "Unknown",
                "department": "Unknown",
                "employee_status": None,
                "assigned_work_area": "",
                "assigned_camera": "",
                "photo_filename": "",
                "candidate_employee_id": None,
                "similarity_score": round(best_sim, 4) if best_sim > -1.0 else None,
                "match_confidence": conf if best_sim > -1.0 else 0.0,
                "threshold_used": round(thr, 4),
            })

    return results


def attach_faces_to_people(people: list, face_results: list) -> list:
    """Pair each detected face result with its containing YOLOv8 person box."""
    used_faces = set()
    for p in people:
        px1, py1, px2, py2 = p["box"]
        pw = max(1.0, px2 - px1)
        ph = max(1.0, py2 - py1)
        # Expand person box slightly horizontally and at top
        ex1, ey1 = px1 - pw * 0.15, py1 - ph * 0.10
        ex2, ey2 = px2 + pw * 0.15, py1 + ph * 0.72

        best_idx = None
        best_score = -1.0
        for idx, fr in enumerate(face_results):
            if idx in used_faces:
                continue
            fx1, fy1, fx2, fy2 = fr["face_box"]
            fcx, fcy = (fx1 + fx2) / 2.0, (fy1 + fy2) / 2.0
            if not (ex1 <= fcx <= ex2 and ey1 <= fcy <= ey2):
                continue
            # Prefer larger faces and verified matches closer to top-center
            cx = (px1 + px2) / 2.0
            dist = abs(fcx - cx) / pw
            score = (fx2 - fx1) * (fy2 - fy1) - dist * 500.0
            if score > best_score:
                best_score = score
                best_idx = idx

        if best_idx is not None:
            used_faces.add(best_idx)
            p["face"] = face_results[best_idx]
        else:
            p["face"] = None

    return people
