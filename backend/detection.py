import threading
import cv2
from ultralytics import YOLO
from database import ROOT

MODELS = [YOLO("yolov8n.pt")]

for name in ("ppe.pt", "fire.pt"):
    if (ROOT / "weights" / name).exists():
        MODELS.append(YOLO(str(ROOT / "weights" / name)))

LOCK = threading.Lock()

COLORS = {
    "danger": (68, 23, 255),
    "safe": (156, 255, 0),
    "warning": (0, 184, 255)
}

PPE_POS = {
    "helmet": "helmet",
    "hardhat": "helmet",
    "hard-hat": "helmet",
    "vest": "vest",
    "safety-vest": "vest",
    "glove": "gloves",
    "gloves": "gloves",
    "boot": "boots",
    "boots": "boots",
    "safety-boot": "boots",
    "safety-boots": "boots",
    "shoe": "boots",
    "shoes": "boots",
    "safety-shoes": "boots",
    "goggle": "goggles",
    "goggles": "goggles",
    "glasses": "goggles",
    "safety-glasses": "goggles",
}

PPE_NEG = {
    "no-helmet": "helmet",
    "no-hardhat": "helmet",
    "no-hard-hat": "helmet",
    "no-vest": "vest",
    "no-safety-vest": "vest",
    "no-glove": "gloves",
    "no-gloves": "gloves",
    "no-boot": "boots",
    "no-boots": "boots",
    "no-safety-boot": "boots",
    "no-safety-boots": "boots",
    "no-shoe": "boots",
    "no-shoes": "boots",
    "no-safety-shoes": "boots",
    "no-goggle": "goggles",
    "no-goggles": "goggles",
    "no-glasses": "goggles",
    "no-safety-glasses": "goggles",
}

NON_PPE_LABELS = {
    "person", "car", "truck", "bus", "forklift", "fire", "smoke", "fall", "fallen", "restricted-zone"
}


def _norm(label):
    return label.lower().replace("_", "-").replace(" ", "-").strip()


def severity(label):
    n = _norm(label)

    if n.startswith("no-") or n in (
        "fire", "smoke", "fall", "fallen", "restricted-zone"
    ):
        return "danger"

    if any(k in n for k in (
        "helmet", "hardhat", "vest", "glove", "boot", "goggle", "shoe", "glasses"
    )):
        return "safe"

    return "warning"


REQUIRED_PPE_FIELDS = ("helmet", "vest", "gloves", "boots")
ALL_PPE_FIELDS = ("helmet", "vest", "gloves", "boots", "goggles")
MIN_REGION_LUMA = 22.0


def detect(img, conf=0.4, zone=""):
    out = []
    h, w = img.shape[:2]
    has_yolo_person = False
    ppe_person_fallback = []

    ppe_neg_conf = min(float(conf), 0.20)
    ppe_pos_conf = min(float(conf), 0.25)
    ppe_infer_conf = min(ppe_neg_conf, ppe_pos_conf)

    with LOCK:
        for i, m in enumerate(MODELS):
            infer_conf = ppe_infer_conf if i == 1 else float(conf)

            for b in m(img, conf=infer_conf, verbose=False)[0].boxes:
                label = m.names[int(b.cls)]
                score = float(b.conf)
                norm = _norm(label)
                box = [float(v) for v in b.xyxy[0]]

                # General YOLO: allow only people and vehicles
                if i == 0:
                    if label not in ("person", "truck", "car", "bus"):
                        continue
                    if label == "person":
                        has_yolo_person = True
                    out.append({
                        "label": label,
                        "conf": score,
                        "box": box,
                        "severity": severity(label)
                    })
                    continue

                # PPE model: keep Person only as fallback if yolov8n missed everyone
                if i == 1 and norm == "person":
                    if score >= min(float(conf), 0.35):
                        ppe_person_fallback.append({
                            "label": "person",
                            "conf": score,
                            "box": box,
                            "severity": severity("person")
                        })
                    continue

                # Dedicated thresholds for PPE positive/negative classes
                if i == 1:
                    if norm in PPE_NEG and score < ppe_neg_conf:
                        continue
                    if norm in PPE_POS and score < ppe_pos_conf:
                        continue
                    if norm not in PPE_NEG and norm not in PPE_POS and score < float(conf):
                        continue

                out.append({
                    "label": label,
                    "conf": score,
                    "box": box,
                    "severity": severity(label)
                })

    if not has_yolo_person and ppe_person_fallback:
        out.extend(ppe_person_fallback)

    # Restricted zone detection
    if zone:
        x1, y1, x2, y2 = map(float, zone.split(","))

        for d in [d for d in out if d["label"].lower() == "person"]:

            fx = (d["box"][0] + d["box"][2]) / 2 / w
            fy = d["box"][3] / h

            if x1 <= fx <= x2 and y1 <= fy <= y2:
                out.append({
                    **d,
                    "label": "restricted-zone",
                    "severity": "danger"
                })

    return out


def annotate(img, dets):

    for d in dets:

        x1, y1, x2, y2 = map(int, d["box"])
        c = COLORS[d["severity"]]

        cv2.rectangle(img, (x1, y1), (x2, y2), c, 2)

        cv2.putText(
            img,
            f'{d["label"].upper()} {d["conf"]:.0%}',
            (x1, max(18, y1 - 6)),
            0,
            0.6,
            c,
            2
        )

    return img


def _box_ioa(inner, outer):
    """Intersection area divided by inner box area."""
    ix1 = max(inner[0], outer[0])
    iy1 = max(inner[1], outer[1])
    ix2 = min(inner[2], outer[2])
    iy2 = min(inner[3], outer[3])
    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    inter = iw * ih
    area = max(1.0, (inner[2] - inner[0]) * (inner[3] - inner[1]))
    return inter / area


def _expand_person_box(box, w, h):
    bw = box[2] - box[0]
    bh = box[3] - box[1]
    return [
        max(0.0, box[0] - bw * 0.15),
        max(0.0, box[1] - bh * 0.12),
        min(float(w), box[2] + bw * 0.15),
        min(float(h), box[3] + bh * 0.10),
    ]


def _match_person(ppe_box, persons, w, h):
    pcx = (ppe_box[0] + ppe_box[2]) / 2.0
    pcy = (ppe_box[1] + ppe_box[3]) / 2.0
    best_idx = None
    best_score = 0.0

    for idx, p in enumerate(persons):
        ex = _expand_person_box(p["box"], w, h)
        inside = ex[0] <= pcx <= ex[2] and ex[1] <= pcy <= ex[3]
        ioa = _box_ioa(ppe_box, ex)
        if not inside and ioa < 0.25:
            continue
        score = ioa + (0.5 if inside else 0.0)
        if score > best_score:
            best_score = score
            best_idx = idx

    return best_idx


def _make_person_entry(box, conf):
    return {
        "box": [float(v) for v in box],
        "confidence": float(conf),
        "helmet_status": "Unknown",
        "vest_status": "Unknown",
        "gloves_status": "Unknown",
        "boots_status": "Unknown",
        "goggles_status": "Unknown",
        "other_ppe": {},
        "violations": [],
        "ppe_scores": {k: {"pos": 0.0, "neg": 0.0, "neg_label": ""} for k in ALL_PPE_FIELDS},
        "ppe_sources": {k: "none" for k in ALL_PPE_FIELDS},
        "region_visibility": {"head": False, "torso": False, "hands": False, "feet": False},
    }


def _recompute_compliance(e):
    has_restricted = any("restricted" in str(v).lower() for v in e["violations"])
    req_vals = [e[f"{k}_status"] for k in REQUIRED_PPE_FIELDS]
    if any(v == "Not Detected" for v in req_vals) or has_restricted:
        e["compliance_status"] = "Non-Compliant"
    elif all(v == "Detected" for v in req_vals):
        e["compliance_status"] = "Compliant"
    else:
        e["compliance_status"] = "Unverified"


def _apply_ppe(entry, det):
    label = det["label"]
    score = float(det.get("conf", 0.0))
    n = _norm(label)

    if n == "restricted-zone":
        if label not in entry["violations"]:
            entry["violations"].append(label)
        return

    if n in PPE_NEG:
        field = PPE_NEG[n]
        sc = entry["ppe_scores"][field]
        if score >= sc["neg"]:
            sc["neg"] = score
            sc["neg_label"] = label
        return

    if n in PPE_POS:
        field = PPE_POS[n]
        sc = entry["ppe_scores"][field]
        if score >= sc["pos"]:
            sc["pos"] = score
        return

    if n not in NON_PPE_LABELS:
        if n.startswith("no-"):
            item_name = n[3:].replace("-", " ").title()
            entry["other_ppe"][item_name] = "Not Detected"
            if label not in entry["violations"]:
                entry["violations"].append(label)
        elif det.get("severity") == "safe":
            item_name = n.replace("-", " ").title()
            if entry["other_ppe"].get(item_name) != "Not Detected":
                entry["other_ppe"][item_name] = "Detected"


def _resolve_ppe_scores(entry):
    for field in ALL_PPE_FIELDS:
        sc = entry["ppe_scores"][field]
        pos = sc["pos"]
        neg = sc["neg"]
        if pos > 0 and neg > 0:
            # Higher-confidence model output wins (tie favors safety violation)
            if pos > neg:
                entry[f"{field}_status"] = "Detected"
            else:
                entry[f"{field}_status"] = "Not Detected"
                lbl = sc["neg_label"] or f"no_{field}"
                if lbl not in entry["violations"]:
                    entry["violations"].append(lbl)
            entry["ppe_sources"][field] = "model"
        elif neg > 0:
            entry[f"{field}_status"] = "Not Detected"
            lbl = sc["neg_label"] or f"no_{field}"
            if lbl not in entry["violations"]:
                entry["violations"].append(lbl)
            entry["ppe_sources"][field] = "model"
        elif pos > 0:
            entry[f"{field}_status"] = "Detected"
            entry["ppe_sources"][field] = "model"


def _region_luma(img, x1, y1, x2, y2):
    h, w = img.shape[:2]
    rx1, ry1 = max(0, int(x1)), max(0, int(y1))
    rx2, ry2 = min(w, int(x2)), min(h, int(y2))
    if rx2 - rx1 < 8 or ry2 - ry1 < 8:
        return 0.0
    crop = img[ry1:ry2, rx1:rx2]
    if crop.size == 0:
        return 0.0
    return float(crop.mean())


def apply_visibility_checks(img, people):
    """Evaluate anatomical region visibility (head, torso, hands, feet) using
    person bounding boxes, optional YuNet face_box, and region brightness.
    Marks clearly visible missing PPE as 'Not Detected' while keeping
    out-of-frame / obscured / too-dark regions honestly 'Unknown'."""
    if img is None or not people:
        return people
    h, w = img.shape[:2]

    for e in people:
        px1, py1, px2, py2 = e["box"]
        pw = max(1.0, px2 - px1)
        ph = max(1.0, py2 - py1)
        face = e.get("face")
        fbox = face.get("face_box") if face and face.get("face_box") else None

        if fbox and len(fbox) == 4:
            fx1, fy1, fx2, fy2 = fbox
            fh = max(1.0, fy2 - fy1)
            head_luma = _region_luma(img, fx1, max(0.0, fy1 - fh * 0.35), fx2, fy2)
            head_visible = fh >= 32 and fy1 >= 4 and head_luma >= MIN_REGION_LUMA

            # Torso is visible when meaningful shoulder/chest region sits below chin
            torso_h = py2 - fy2
            torso_luma = _region_luma(img, px1 + pw * 0.1, fy2, px2 - pw * 0.1, py2)
            torso_visible = torso_h >= max(36.0, 0.32 * fh) and torso_luma >= MIN_REGION_LUMA

            # Hands/arms typically become visible in waist-up or full-body shots
            hands_visible = torso_h >= 1.65 * fh and py2 <= h - 6 and _region_luma(img, px1, fy2 + 0.5 * fh, px2, py2) >= MIN_REGION_LUMA

            # Feet require full-body framing with bottom inside frame
            body_from_head = py2 - max(0.0, fy1 - fh * 0.3)
            feet_visible = body_from_head >= 4.0 * fh and py2 <= h - 4 and _region_luma(img, px1, py2 - 0.14 * ph, px2, py2) >= MIN_REGION_LUMA
        else:
            aspect = ph / pw
            head_luma = _region_luma(img, px1 + pw * 0.15, py1, px2 - pw * 0.15, py1 + ph * 0.28)
            head_visible = ph >= 85 and py1 >= 2 and head_luma >= MIN_REGION_LUMA

            torso_luma = _region_luma(img, px1 + pw * 0.1, py1 + ph * 0.25, px2 - pw * 0.1, py1 + ph * 0.62)
            torso_visible = ph >= 115 and aspect >= 1.05 and torso_luma >= MIN_REGION_LUMA

            hands_luma = _region_luma(img, px1, py1 + ph * 0.40, px2, py1 + ph * 0.72)
            hands_visible = ph >= 150 and aspect >= 1.65 and py2 <= h - 6 and hands_luma >= MIN_REGION_LUMA

            feet_luma = _region_luma(img, px1, py2 - ph * 0.14, px2, py2)
            feet_visible = ph >= 170 and aspect >= 1.95 and py2 <= h - 4 and feet_luma >= MIN_REGION_LUMA

        vis = {
            "head": bool(head_visible),
            "torso": bool(torso_visible),
            "hands": bool(hands_visible),
            "feet": bool(feet_visible),
        }
        e["region_visibility"] = vis

        checks = [
            ("helmet", "head", "no_helmet"),
            ("vest", "torso", "no_vest"),
            ("gloves", "hands", "no_gloves"),
            ("boots", "feet", "no_boots"),
        ]
        for field, region_key, v_label in checks:
            if e[f"{field}_status"] == "Unknown" and vis[region_key]:
                e[f"{field}_status"] = "Not Detected"
                e["ppe_sources"][field] = "visibility_check"
                if v_label not in e["violations"]:
                    e["violations"].append(v_label)

        _recompute_compliance(e)

    return people


def analyze_people(img, dets):
    """Associate YOLO person detections with PPE and violation detections."""
    h, w = img.shape[:2]
    persons = [d for d in dets if d["label"].lower() == "person"]
    ppe_dets = [d for d in dets if d["label"].lower() != "person" and _norm(d["label"]) not in ("car", "truck", "bus", "forklift", "fire", "smoke", "fall", "fallen")]

    entries = [_make_person_entry(p["box"], p["conf"]) for p in persons]
    unmatched = []

    for d in ppe_dets:
        idx = _match_person(d["box"], persons, w, h) if persons else None
        if idx is not None:
            _apply_ppe(entries[idx], d)
        else:
            # Keep unmatched PPE items (positive or negative) for close-up fallback
            n = _norm(d["label"])
            if n in PPE_POS or n in PPE_NEG or (n not in NON_PPE_LABELS and (n.startswith("no-") or d.get("severity") == "safe")):
                unmatched.append(d)

    # Fallback: if PPE/violation detected with no matching person box (e.g., close-up webcam)
    if not entries and unmatched:
        x1 = min(d["box"][0] for d in unmatched)
        y1 = min(d["box"][1] for d in unmatched)
        x2 = max(d["box"][2] for d in unmatched)
        y2 = max(d["box"][3] for d in unmatched)
        conf = max(d["conf"] for d in unmatched)
        e = _make_person_entry([x1, y1, x2, y2], conf)
        for d in unmatched:
            _apply_ppe(e, d)
        entries.append(e)

    for e in entries:
        _resolve_ppe_scores(e)
        _recompute_compliance(e)

    return entries


def crop_person(img, box, pad=0.14):
    h, w = img.shape[:2]
    if not box or len(box) != 4:
        return img.copy()
    x1, y1, x2, y2 = box
    bw = max(1.0, x2 - x1)
    bh = max(1.0, y2 - y1)
    cx1 = max(0, int(x1 - bw * pad))
    cy1 = max(0, int(y1 - bh * pad))
    cx2 = min(w, int(x2 + bw * pad))
    cy2 = min(h, int(y2 + bh * pad))
    if cx2 - cx1 < 16 or cy2 - cy1 < 16:
        return img.copy()
    return img[cy1:cy2, cx1:cx2].copy()