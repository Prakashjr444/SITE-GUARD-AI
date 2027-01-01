import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import AdminGate from "../components/AdminGate";
import { api } from "../services/api";

const ROLE_OPTIONS = [
  "Worker",
  "Supervisor",
  "Security Guard",
  "Manager",
  "Engineer",
  "Technician",
  "Contractor",
  "Visitor",
];

const SHIFT_OPTIONS = [
  "Morning (06:00 - 14:00)",
  "Afternoon (14:00 - 22:00)",
  "Night (22:00 - 06:00)",
  "General (09:00 - 18:00)",
];

const INITIAL_FORM = {
  employee_id: "",
  full_name: "",
  job_role: "Worker",
  department: "",
  contact_number: "",
  email: "",
  assigned_work_area: "",
  assigned_camera: "",
  shift_timing: "General (09:00 - 18:00)",
  status: "active",
  consent_granted: false,
};

function RegistrationForm() {
  const [form, setForm] = useState(INITIAL_FORM);
  const [photo, setPhoto] = useState(null);
  const [preview, setPreview] = useState("");
  const [cameras, setCameras] = useState([]);
  const [engine, setEngine] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);

  useEffect(() => {
    api("/cameras").then(setCameras).catch(() => {});
    api("/employees/engine-status").then(setEngine).catch(() => {});
  }, []);

  useEffect(() => {
    return () => {
      if (preview) URL.revokeObjectURL(preview);
    };
  }, [preview]);

  function setField(key, value) {
    setForm(prev => ({ ...prev, [key]: value }));
  }

  function handlePhotoChange(file) {
    if (preview) URL.revokeObjectURL(preview);
    if (!file) {
      setPhoto(null);
      setPreview("");
      return;
    }
    setPhoto(file);
    setPreview(URL.createObjectURL(file));
    setError("");
  }

  async function submit(e) {
    e.preventDefault();
    setError("");
    setResult(null);

    if (photo && !form.consent_granted) {
      setError("You must confirm explicit employee consent before uploading and processing a face photo.");
      return;
    }

    setBusy(true);
    try {
      const fd = new FormData();
      Object.entries(form).forEach(([k, v]) => fd.append(k, String(v)));
      if (photo) fd.append("photo", photo);

      const res = await api("/employees", { method: "POST", body: fd });
      setResult(res);
      setForm(INITIAL_FORM);
      handlePhotoChange(null);
    } catch (err) {
      setError(err.message || "Registration failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="panel sg-engine-banner">
        <div>
          <strong>Face Matching Engine:</strong>{" "}
          {engine ? (
            engine.ready ? (
              <span className="pdd-pill pdd-pill-ok">READY — {engine.model_name}</span>
            ) : (
              <span className="pdd-pill pdd-pill-bad">UNAVAILABLE — {engine.error}</span>
            )
          ) : (
            <span className="pdd-text-muted">Checking status…</span>
          )}
        </div>
        <div className="row" style={{ margin: 0 }}>
          {engine?.encryption_ready && (
            <span className="pdd-pill pdd-pill-ok">Fernet AES Encryption Active</span>
          )}
          <Link className="btn" to="/employees">
            Manage Employees
          </Link>
        </div>
      </div>

      <form className="panel sg-emp-form" onSubmit={submit}>
        <h2>Employee Registration</h2>
        <p className="pdd-subtitle">
          Register employee details and (with explicit consent) upload a clear single-person front-facing photo to generate an encrypted facial reference template.
        </p>

        <div className="sg-form-grid">
          <label>
            <span>Employee ID *</span>
            <input
              required
              placeholder="e.g. EMP001"
              value={form.employee_id}
              onChange={e => setField("employee_id", e.target.value.toUpperCase())}
            />
          </label>

          <label>
            <span>Full Name *</span>
            <input
              required
              placeholder="e.g. Prakash Kumar"
              value={form.full_name}
              onChange={e => setField("full_name", e.target.value)}
            />
          </label>

          <label>
            <span>Job Role *</span>
            <select
              value={form.job_role}
              onChange={e => setField("job_role", e.target.value)}
            >
              {ROLE_OPTIONS.map(r => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          </label>

          <label>
            <span>Department *</span>
            <input
              required
              placeholder="e.g. Production"
              value={form.department}
              onChange={e => setField("department", e.target.value)}
            />
          </label>

          <label>
            <span>Contact Number</span>
            <input
              type="tel"
              placeholder="e.g. +91 9876543210"
              value={form.contact_number}
              onChange={e => setField("contact_number", e.target.value)}
            />
          </label>

          <label>
            <span>Email ID</span>
            <input
              type="email"
              placeholder="e.g. prakash@company.com"
              value={form.email}
              onChange={e => setField("email", e.target.value)}
            />
          </label>

          <label>
            <span>Assigned Work Area</span>
            <input
              placeholder="e.g. Assembly Line A"
              value={form.assigned_work_area}
              onChange={e => setField("assigned_work_area", e.target.value)}
            />
          </label>

          <label>
            <span>Assigned Camera</span>
            <input
              list="sg-camera-list"
              placeholder="e.g. CAM 1 or lab"
              value={form.assigned_camera}
              onChange={e => setField("assigned_camera", e.target.value)}
            />
            <datalist id="sg-camera-list">
              {cameras.map(c => (
                <option key={c.id} value={c.name} />
              ))}
              <option value="lab" />
              <option value="CAM 1" />
            </datalist>
          </label>

          <label>
            <span>Shift Timing</span>
            <input
              list="sg-shift-list"
              value={form.shift_timing}
              onChange={e => setField("shift_timing", e.target.value)}
              placeholder="e.g. Morning (06:00 - 14:00)"
            />
            <datalist id="sg-shift-list">
              {SHIFT_OPTIONS.map(s => (
                <option key={s} value={s} />
              ))}
            </datalist>
          </label>

          <label>
            <span>Employee Status</span>
            <select
              value={form.status}
              onChange={e => setField("status", e.target.value)}
            >
              <option value="active">Active</option>
              <option value="inactive">Inactive</option>
            </select>
          </label>
        </div>

        <div className="sg-photo-upload-box">
          <div className="sg-photo-preview">
            {preview ? (
              <img src={preview} alt="Employee photo preview" />
            ) : (
              <span>No photo selected</span>
            )}
          </div>
          <div className="sg-photo-controls">
            <h3>Employee Photo Upload</h3>
            <p className="pdd-subtitle">
              Upload a clear, well-lit, front-facing photo containing <strong>only this employee</strong>. The system checks face usability with YuNet and stores an encrypted SFace template — raw templates are never exposed to the frontend.
            </p>
            <div className="row">
              <label className="btn">
                Choose Photo (JPG / PNG)
                <input
                  hidden
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  onChange={e => handlePhotoChange(e.target.files?.[0] || null)}
                />
              </label>
              {photo && (
                <button type="button" onClick={() => handlePhotoChange(null)}>
                  Remove Photo
                </button>
              )}
            </div>
            <label className="sg-consent-box">
              <input
                type="checkbox"
                checked={form.consent_granted}
                onChange={e => setField("consent_granted", e.target.checked)}
              />
              <span>
                <strong>Explicit Biometric Consent:</strong> I confirm this employee has voluntarily consented to their photo being processed into an encrypted facial reference template solely for workplace safety monitoring inside SITE-GUARD-AI. No external databases or social media are used, and consent may be withdrawn at any time to permanently delete the template and photo.
              </span>
            </label>
          </div>
        </div>

        {error && (
          <p className="pdd-error" role="alert">
            {error}
          </p>
        )}

        {result && (
          <div className="sg-success-box" role="status">
            <strong>{result.message}</strong>
            <p>
              Employee ID: <b>{result.employee.employee_id}</b> | Name: <b>{result.employee.full_name}</b> | Role: <b>{result.employee.job_role}</b> | Department: <b>{result.employee.department}</b>
            </p>
            {result.face_check && (
              <p>
                Face check passed — Quality Score: <b>{Math.round(result.face_check.quality_score * 100)}%</b> | Detection Confidence: <b>{Math.round(result.face_check.face_score * 100)}%</b>
              </p>
            )}
          </div>
        )}

        <div className="row">
          <button type="submit" disabled={busy}>
            {busy ? "Processing & Registering…" : "Register Employee"}
          </button>
          <button
            type="button"
            onClick={() => {
              setForm(INITIAL_FORM);
              handlePhotoChange(null);
              setError("");
              setResult(null);
            }}
          >
            Reset Form
          </button>
        </div>
      </form>
    </>
  );
}

export default function EmployeeRegistration() {
  return (
    <>
      <h1>Employee Registration</h1>
      <AdminGate title="Administrator Sign-In Required">
        <RegistrationForm />
      </AdminGate>
    </>
  );
}
