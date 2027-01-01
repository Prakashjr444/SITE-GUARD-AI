import sqlite3, pathlib, json
from datetime import datetime

ROOT = pathlib.Path(__file__).parent


def q(sql, args=()):
    c = sqlite3.connect(ROOT / "site.db", timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    with c:
        cur = c.execute(sql, args)
        out = [dict(r) for r in cur.fetchall()] if cur.description else cur.lastrowid
    c.close()
    return out


# Enable WAL mode once so concurrent live WebSocket scans + dashboard reads don't lock
try:
    _wal_conn = sqlite3.connect(ROOT / "site.db", timeout=15)
    _wal_conn.execute("PRAGMA journal_mode=WAL")
    _wal_conn.close()
except Exception:
    pass


q("CREATE TABLE IF NOT EXISTS incidents(id INTEGER PRIMARY KEY,time TEXT,camera TEXT,label TEXT,conf REAL,image TEXT,ack INT DEFAULT 0)")
q("CREATE TABLE IF NOT EXISTS scans(id INTEGER PRIMARY KEY,time TEXT,camera TEXT,people INT,violations INT)")
q("CREATE TABLE IF NOT EXISTS cameras(id INTEGER PRIMARY KEY,name TEXT,location TEXT,kind TEXT,url TEXT,zone TEXT,status TEXT DEFAULT 'untested',last_active TEXT)")
q("""CREATE TABLE IF NOT EXISTS persons(
    person_id TEXT PRIMARY KEY,
    name TEXT NOT NULL DEFAULT 'Unknown',
    role TEXT NOT NULL DEFAULT 'Unknown',
    notes TEXT DEFAULT '',
    created_at TEXT
)""")

# Employee Registration & Management
q("""CREATE TABLE IF NOT EXISTS employees(
    employee_id TEXT PRIMARY KEY,
    full_name TEXT NOT NULL,
    photo_filename TEXT,
    job_role TEXT NOT NULL DEFAULT 'Unknown',
    department TEXT NOT NULL DEFAULT 'Unknown',
    contact_number TEXT DEFAULT '',
    email TEXT DEFAULT '',
    assigned_work_area TEXT DEFAULT '',
    assigned_camera TEXT DEFAULT '',
    shift_timing TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    consent_status TEXT NOT NULL DEFAULT 'pending',
    consent_timestamp TEXT,
    consent_text_version TEXT DEFAULT 'v1',
    consent_withdrawn_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)""")

# Encrypted Biometric Facial Reference Templates (never returned via frontend APIs)
q("""CREATE TABLE IF NOT EXISTS employee_face_templates(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id TEXT NOT NULL UNIQUE,
    model_name TEXT NOT NULL,
    encrypted_embedding BLOB NOT NULL,
    face_quality_score REAL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(employee_id) REFERENCES employees(employee_id) ON DELETE CASCADE
)""")

q("""CREATE TABLE IF NOT EXISTS person_detections(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id TEXT NOT NULL,
    person_name TEXT NOT NULL DEFAULT 'Unknown',
    role TEXT NOT NULL DEFAULT 'Unknown',
    camera TEXT NOT NULL,
    camera_id INTEGER,
    time TEXT NOT NULL,
    image TEXT,
    helmet_status TEXT NOT NULL DEFAULT 'Unknown',
    vest_status TEXT NOT NULL DEFAULT 'Unknown',
    gloves_status TEXT NOT NULL DEFAULT 'Unknown',
    boots_status TEXT NOT NULL DEFAULT 'Unknown',
    goggles_status TEXT NOT NULL DEFAULT 'Unknown',
    other_ppe_json TEXT NOT NULL DEFAULT '{}',
    compliance_status TEXT NOT NULL DEFAULT 'Unknown',
    violations_json TEXT NOT NULL DEFAULT '[]',
    confidence REAL NOT NULL DEFAULT 0.0,
    box_json TEXT NOT NULL DEFAULT '[]',
    source_incident_id INTEGER UNIQUE
)""")


def _ensure_column(table, col, col_def):
    existing = {r["name"] for r in q(f"PRAGMA table_info({table})")}
    if col not in existing:
        q(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")


# Safe schema evolution for employee identity + face match metadata on person_detections
_ensure_column("person_detections", "employee_id", "TEXT")
_ensure_column("person_detections", "department", "TEXT DEFAULT 'Unknown'")
_ensure_column("person_detections", "identification_status", "TEXT DEFAULT 'Unknown Person'")
_ensure_column("person_detections", "match_confidence", "REAL")
_ensure_column("person_detections", "similarity_score", "REAL")
_ensure_column("person_detections", "manual_verified", "INT DEFAULT 0")
_ensure_column("person_detections", "face_box_json", "TEXT DEFAULT '[]'")
_ensure_column("person_detections", "employee_status", "TEXT")
_ensure_column("person_detections", "assigned_work_area", "TEXT")

# Employee Identification Log
q("""CREATE TABLE IF NOT EXISTS employee_identifications(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id TEXT,
    candidate_employee_id TEXT,
    person_detection_id INTEGER,
    camera TEXT NOT NULL,
    camera_id INTEGER,
    time TEXT NOT NULL,
    identification_status TEXT NOT NULL,
    similarity_score REAL,
    match_confidence REAL,
    threshold_used REAL,
    manual_verified INT DEFAULT 0,
    verified_by TEXT,
    notes TEXT DEFAULT '',
    snapshot_image TEXT,
    FOREIGN KEY(employee_id) REFERENCES employees(employee_id) ON DELETE SET NULL,
    FOREIGN KEY(person_detection_id) REFERENCES person_detections(id) ON DELETE SET NULL
)""")

# Normalized PPE Violation Records linked to person detections & employees
q("""CREATE TABLE IF NOT EXISTS ppe_violations(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_detection_id INTEGER NOT NULL,
    employee_id TEXT,
    camera TEXT NOT NULL,
    time TEXT NOT NULL,
    violation_label TEXT NOT NULL,
    missing_equipment TEXT,
    confidence REAL DEFAULT 0.0,
    ack INT DEFAULT 0,
    UNIQUE(person_detection_id, violation_label),
    FOREIGN KEY(person_detection_id) REFERENCES person_detections(id) ON DELETE CASCADE,
    FOREIGN KEY(employee_id) REFERENCES employees(employee_id) ON DELETE SET NULL
)""")

# Persisted App Settings (e.g., face match threshold)
q("""CREATE TABLE IF NOT EXISTS app_settings(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
)""")

# Admin Session Tokens (hashed)
q("""CREATE TABLE IF NOT EXISTS admin_sessions(
    token_hash TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
)""")

# Live Scan Sessions (one row per Start -> Stop Live Scan)
q("""CREATE TABLE IF NOT EXISTS scan_sessions(
    session_id TEXT PRIMARY KEY,
    camera TEXT NOT NULL,
    camera_id INTEGER,
    start_time TEXT NOT NULL,
    end_time TEXT,
    duration_seconds REAL DEFAULT 0.0,
    status TEXT NOT NULL DEFAULT 'active',
    total_frames INT DEFAULT 0,
    total_employees INT DEFAULT 0,
    total_unknown INT DEFAULT 0,
    compliant_count INT DEFAULT 0,
    non_compliant_count INT DEFAULT 0,
    unverified_count INT DEFAULT 0,
    created_at TEXT NOT NULL
)""")

# Consolidated Employee Safety Scan Reports
# UNIQUE(session_id, report_key) guarantees ONE record per employee per session
q("""CREATE TABLE IF NOT EXISTS session_employee_reports(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    report_key TEXT NOT NULL,
    employee_id TEXT,
    employee_name TEXT NOT NULL DEFAULT 'Unknown Person',
    job_role TEXT NOT NULL DEFAULT 'Unknown',
    department TEXT NOT NULL DEFAULT 'Unknown',
    camera TEXT NOT NULL,
    camera_id INTEGER,
    snapshot_image TEXT,
    identification_status TEXT NOT NULL DEFAULT 'Unknown Person',
    best_match_confidence REAL DEFAULT 0.0,
    best_similarity_score REAL,
    first_detected_time TEXT NOT NULL,
    last_detected_time TEXT NOT NULL,
    duration_seconds REAL DEFAULT 0.0,
    frames_detected INT DEFAULT 1,
    helmet_status TEXT NOT NULL DEFAULT 'UNKNOWN',
    vest_status TEXT NOT NULL DEFAULT 'UNKNOWN',
    gloves_status TEXT NOT NULL DEFAULT 'UNKNOWN',
    boots_status TEXT NOT NULL DEFAULT 'UNKNOWN',
    goggles_status TEXT NOT NULL DEFAULT 'UNKNOWN',
    ppe_counts_json TEXT NOT NULL DEFAULT '{}',
    missing_equipment_json TEXT NOT NULL DEFAULT '[]',
    violations_json TEXT NOT NULL DEFAULT '[]',
    total_violations INT DEFAULT 0,
    compliance_status TEXT NOT NULL DEFAULT 'UNVERIFIED',
    manual_verified INT DEFAULT 0,
    updated_at TEXT NOT NULL,
    UNIQUE(session_id, report_key),
    FOREIGN KEY(session_id) REFERENCES scan_sessions(session_id) ON DELETE CASCADE,
    FOREIGN KEY(employee_id) REFERENCES employees(employee_id) ON DELETE SET NULL
)""")

# Seed default face match threshold if absent
if not q("SELECT value FROM app_settings WHERE key='face_match_threshold'"):
    q(
        "INSERT OR IGNORE INTO app_settings(key, value, updated_at) VALUES(?,?,?)",
        ("face_match_threshold", "0.38", datetime.now().isoformat(timespec="seconds")),
    )


def _backfill_person_detections_from_incidents():
    """Idempotently import historical person/PPE incident rows already in site.db.
    Never invents names, roles, or unrecorded PPE statuses."""
    label_to_field = {
        "no-helmet": "helmet_status",
        "no-hardhat": "helmet_status",
        "no-hard-hat": "helmet_status",
        "no-vest": "vest_status",
        "no-safety-vest": "vest_status",
        "no-glove": "gloves_status",
        "no-gloves": "gloves_status",
        "no-boot": "boots_status",
        "no-boots": "boots_status",
        "no-safety-boot": "boots_status",
        "no-safety-boots": "boots_status",
        "no-shoe": "boots_status",
        "no-shoes": "boots_status",
        "no-safety-shoes": "boots_status",
        "no-goggle": "goggles_status",
        "no-goggles": "goggles_status",
        "no-glasses": "goggles_status",
    }
    rows = q(
        """SELECT i.* FROM incidents i
           LEFT JOIN person_detections pd ON pd.source_incident_id = i.id
           WHERE pd.id IS NULL"""
    )
    cams = {c["name"].strip().lower(): c["id"] for c in q("SELECT id, name FROM cameras")}
    for r in rows:
        norm = (r["label"] or "").lower().replace("_", "-").replace(" ", "-").strip()
        if norm not in label_to_field and norm != "restricted-zone":
            continue
        statuses = {
            "helmet_status": "Unknown",
            "vest_status": "Unknown",
            "gloves_status": "Unknown",
            "boots_status": "Unknown",
            "goggles_status": "Unknown",
        }
        if norm in label_to_field:
            statuses[label_to_field[norm]] = "Not Detected"
        cam_name = r["camera"] or "Unknown"
        cam_id = cams.get(cam_name.strip().lower())
        q(
            """INSERT OR IGNORE INTO person_detections(
                person_id, person_name, role, camera, camera_id, time, image,
                helmet_status, vest_status, gloves_status, boots_status, goggles_status,
                other_ppe_json, compliance_status, violations_json, confidence, box_json,
                source_incident_id
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                f"INC-{r['id']:04d}",
                "Unknown",
                "Unknown",
                cam_name,
                cam_id,
                r["time"],
                r["image"],
                statuses["helmet_status"],
                statuses["vest_status"],
                statuses["gloves_status"],
                statuses["boots_status"],
                statuses["goggles_status"],
                "{}",
                "Non-Compliant",
                json.dumps([r["label"]]),
                float(r["conf"] or 0.0),
                "[]",
                r["id"],
            ),
        )


_backfill_person_detections_from_incidents()
