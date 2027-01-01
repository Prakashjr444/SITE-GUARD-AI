import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import AdminGate from "../components/AdminGate";
import { API, api, json } from "../services/api";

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

function fmtTime(t) {
  if (!t) return "—";
  return String(t).replace("T", " ");
}

function EmpPhoto({ empId, hasPhoto, name, cacheKey }) {
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    setFailed(false);
  }, [empId, hasPhoto, cacheKey]);

  if (!hasPhoto || failed) {
    return (
      <div className="pdd-img-fallback sg-emp-thumb">
        <span>NO PHOTO</span>
      </div>
    );
  }
  return (
    <img
      src={`${API}/employees/${encodeURIComponent(empId)}/photo?v=${cacheKey || 0}`}
      alt={name}
      className="sg-emp-thumb"
      onError={() => setFailed(true)}
    />
  );
}

function ManagementContent() {
  const [employees, setEmployees] = useState([]);
  const [identifications, setIdentifications] = useState([]);
  const [engine, setEngine] = useState(null);
  const [threshold, setThreshold] = useState(0.38);
  const [search, setSearch] = useState("");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [cacheKey, setCacheKey] = useState(Date.now());
  const [tab, setTab] = useState("employees");

  const [editTarget, setEditTarget] = useState(null);
  const [photoTarget, setPhotoTarget] = useState(null);
  const [photoFile, setPhotoFile] = useState(null);
  const [photoConsent, setPhotoConsent] = useState(true);
  const [historyData, setHistoryData] = useState(null);
  const [busy, setBusy] = useState(false);

  const loadAll = useCallback(async () => {
    try {
      const [emps, eng, ids] = await Promise.all([
        api("/employees"),
        api("/employees/engine-status"),
        api("/identifications"),
      ]);
      setEmployees(emps);
      setEngine(eng);
      setThreshold(eng.threshold ?? 0.38);
      setIdentifications(ids);
      setErr("");
    } catch (e) {
      setErr(e.message || "Failed to load employees.");
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  async function saveThreshold() {
    setBusy(true);
    setMsg("");
    setErr("");
    try {
      await api("/employees/settings/threshold", json("PUT", { threshold: Number(threshold) }));
      setMsg(`Face match confidence threshold updated to ${threshold.toFixed(2)}.`);
      await loadAll();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function saveEdit(e) {
    e.preventDefault();
    if (!editTarget) return;
    setBusy(true);
    setErr("");
    try {
      await api(`/employees/${encodeURIComponent(editTarget.employee_id)}`, json("PUT", editTarget));
      setMsg(`Updated employee ${editTarget.employee_id}.`);
      setEditTarget(null);
      await loadAll();
    } catch (e2) {
      setErr(e2.message);
    } finally {
      setBusy(false);
    }
  }

  async function submitNewPhoto(e) {
    e.preventDefault();
    if (!photoTarget || !photoFile) {
      setErr("Select a photo file first.");
      return;
    }
    setBusy(true);
    setErr("");
    try {
      const fd = new FormData();
      fd.append("consent_granted", String(photoConsent));
      fd.append("photo", photoFile);
      const res = await api(
        `/employees/${encodeURIComponent(photoTarget.employee_id)}/photo`,
        { method: "POST", body: fd }
      );
      setMsg(res.message);
      setPhotoTarget(null);
      setPhotoFile(null);
      setCacheKey(Date.now());
      await loadAll();
    } catch (e2) {
      setErr(e2.message);
    } finally {
      setBusy(false);
    }
  }

  async function withdrawConsent(emp) {
    if (
      !window.confirm(
        `Withdraw biometric consent for ${emp.full_name} (${emp.employee_id})?\n\nThis will permanently delete their facial reference template and stored employee photo.`
      )
    ) {
      return;
    }
    setErr("");
    try {
      const res = await api(`/employees/${encodeURIComponent(emp.employee_id)}/consent/withdraw`, {
        method: "POST",
      });
      setMsg(res.message);
      setCacheKey(Date.now());
      await loadAll();
    } catch (e) {
      setErr(e.message);
    }
  }

  async function deleteEmployee(emp) {
    if (!window.confirm(`Delete employee ${emp.full_name} (${emp.employee_id}) and their facial template?`)) {
      return;
    }
    setErr("");
    try {
      const res = await api(`/employees/${encodeURIComponent(emp.employee_id)}`, { method: "DELETE" });
      setMsg(res.message);
      await loadAll();
    } catch (e) {
      setErr(e.message);
    }
  }

  async function openHistory(emp) {
    setErr("");
    try {
      const h = await api(`/employees/${encodeURIComponent(emp.employee_id)}/history`);
      setHistoryData(h);
    } catch (e) {
      setErr(e.message);
    }
  }

  const filtered = employees.filter(e => {
    const q = search.trim().toLowerCase();
    if (!q) return true;
    return (
      e.employee_id.toLowerCase().includes(q) ||
      e.full_name.toLowerCase().includes(q) ||
      e.job_role.toLowerCase().includes(q) ||
      e.department.toLowerCase().includes(q)
    );
  });

  return (
    <>
      <div className="panel sg-engine-banner">
        <div>
          <strong>Face Matching Engine:</strong>{" "}
          {engine?.ready ? (
            <span className="pdd-pill pdd-pill-ok">ACTIVE — {engine.model_name}</span>
          ) : (
            <span className="pdd-pill pdd-pill-bad">{engine?.error || "Unavailable"}</span>
          )}
        </div>
        <div className="row" style={{ margin: 0 }}>
          <label className="sg-threshold-ctrl">
            <span>Match Threshold: <b>{Number(threshold).toFixed(2)}</b></span>
            <input
              type="range"
              min="0.25"
              max="0.75"
              step="0.01"
              value={threshold}
              onChange={e => setThreshold(parseFloat(e.target.value))}
            />
          </label>
          <button type="button" disabled={busy} onClick={saveThreshold}>
            Save Threshold
          </button>
          <Link className="btn" to="/employees/register">
            + Register Employee
          </Link>
        </div>
      </div>

      {msg && <div className="sg-success-box" role="status">{msg}</div>}
      {err && <p className="pdd-error" role="alert">{err}</p>}

      <div className="row">
        <button
          type="button"
          className={tab === "employees" ? "sg-tab-active" : ""}
          onClick={() => setTab("employees")}
        >
          Registered Employees ({employees.length})
        </button>
        <button
          type="button"
          className={tab === "identifications" ? "sg-tab-active" : ""}
          onClick={() => setTab("identifications")}
        >
          Identification Log ({identifications.length})
        </button>
        {tab === "employees" && (
          <input
            type="search"
            placeholder="Filter by ID, name, role, department…"
            value={search}
            onChange={e => setSearch(e.target.value)}
            style={{ flex: "1 1 240px" }}
          />
        )}
      </div>

      {tab === "employees" && (
        <div className="panel">
          <div className="pdd-table-wrap">
            <table className="pdd-table">
              <thead>
                <tr>
                  <th>Photo</th>
                  <th>Employee</th>
                  <th>Role / Dept</th>
                  <th>Contact</th>
                  <th>Assignment</th>
                  <th>Shift</th>
                  <th>Status</th>
                  <th>Consent &amp; Face Template</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map(emp => (
                  <tr key={emp.employee_id}>
                    <td>
                      <EmpPhoto
                        empId={emp.employee_id}
                        hasPhoto={emp.has_photo}
                        name={emp.full_name}
                        cacheKey={cacheKey}
                      />
                    </td>
                    <td>
                      <div className="pdd-cell-stack">
                        <strong className="pdd-name">{emp.full_name}</strong>
                        <span className="pdd-id-tag">{emp.employee_id}</span>
                      </div>
                    </td>
                    <td>
                      <div className="pdd-cell-stack">
                        <span className="pdd-role-tag">{emp.job_role}</span>
                        <span className="pdd-text-muted">{emp.department}</span>
                      </div>
                    </td>
                    <td>
                      <div className="pdd-cell-stack">
                        <span>{emp.contact_number || "—"}</span>
                        <span className="pdd-text-muted pdd-small">{emp.email || "—"}</span>
                      </div>
                    </td>
                    <td>
                      <div className="pdd-cell-stack">
                        <span>{emp.assigned_work_area || "—"}</span>
                        <span className="pdd-text-muted pdd-small">
                          Cam: {emp.assigned_camera || "Any"}
                        </span>
                      </div>
                    </td>
                    <td className="pdd-nowrap">{emp.shift_timing || "—"}</td>
                    <td>
                      <span className={`pdd-pill ${emp.status === "active" ? "pdd-pill-ok" : "pdd-pill-unk"}`}>
                        {emp.status}
                      </span>
                    </td>
                    <td>
                      <div className="pdd-cell-stack">
                        <span
                          className={`pdd-pill ${
                            emp.consent_status === "granted" && emp.has_face_template
                              ? "pdd-pill-ok"
                              : emp.consent_status === "withdrawn"
                              ? "pdd-pill-bad"
                              : "pdd-pill-unk"
                          }`}
                        >
                          {emp.consent_status === "granted" && emp.has_face_template
                            ? "Consent Granted • Enrolled"
                            : emp.consent_status === "withdrawn"
                            ? "Consent Withdrawn • Deleted"
                            : "No Face Template"}
                        </span>
                        {emp.has_face_template && emp.face_quality_score != null && (
                          <span className="pdd-text-muted pdd-small">
                            Encrypted • Quality {Math.round(emp.face_quality_score * 100)}%
                          </span>
                        )}
                      </div>
                    </td>
                    <td>
                      <div className="sg-action-stack">
                        <button type="button" onClick={() => setEditTarget({ ...emp })}>
                          Edit
                        </button>
                        <button type="button" onClick={() => { setPhotoTarget(emp); setPhotoFile(null); setPhotoConsent(emp.consent_status === "granted"); }}>
                          {emp.has_face_template ? "Update Photo" : "Enroll Face"}
                        </button>
                        <button type="button" onClick={() => openHistory(emp)}>
                          History
                        </button>
                        {emp.has_face_template && (
                          <button type="button" className="pdd-clear-btn" onClick={() => withdrawConsent(emp)}>
                            Withdraw Consent
                          </button>
                        )}
                        <button type="button" className="pdd-clear-btn" onClick={() => deleteEmployee(emp)}>
                          Delete
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
                {filtered.length === 0 && (
                  <tr>
                    <td colSpan="9" style={{ textAlign: "center", padding: 24 }}>
                      No employees registered yet.{" "}
                      <Link to="/employees/register" style={{ color: "#00E5FF" }}>
                        Register the first employee
                      </Link>
                      .
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "identifications" && (
        <div className="panel">
          <div className="pdd-table-wrap">
            <table className="pdd-table">
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Snapshot</th>
                  <th>Camera</th>
                  <th>Status</th>
                  <th>Employee</th>
                  <th>Match Confidence</th>
                  <th>Similarity / Threshold</th>
                  <th>Verification</th>
                </tr>
              </thead>
              <tbody>
                {identifications.map(row => {
                  const isOk = row.identification_status === "Verified Match" || row.identification_status === "Manually Verified";
                  const isUncertain = row.identification_status === "Uncertain Match";
                  return (
                    <tr key={row.id}>
                      <td className="pdd-nowrap">{fmtTime(row.time)}</td>
                      <td>
                        {row.snapshot_image ? (
                          <img className="pdd-thumb" src={`${API}/outputs/${row.snapshot_image}`} alt="Capture" />
                        ) : (
                          "—"
                        )}
                      </td>
                      <td>{row.camera}</td>
                      <td>
                        <span className={`pdd-pill ${isOk ? "pdd-pill-ok" : isUncertain ? "pdd-pill-unk" : "pdd-pill-bad"}`}>
                          {row.identification_status}
                        </span>
                      </td>
                      <td>
                        {row.employee_id ? (
                          <div className="pdd-cell-stack">
                            <b>{row.employee_name || row.employee_id}</b>
                            <span className="pdd-id-tag">{row.employee_id}</span>
                          </div>
                        ) : (
                          <div className="pdd-cell-stack">
                            <span className="pdd-text-muted">Unknown Person</span>
                            {isUncertain && row.candidate_employee_id && (
                              <span className="pdd-small warn">
                                Candidate (unverified): {row.candidate_employee_id}
                              </span>
                            )}
                          </div>
                        )}
                      </td>
                      <td>
                        {row.match_confidence != null ? `${Math.round(row.match_confidence * 100)}%` : "—"}
                      </td>
                      <td className="pdd-nowrap">
                        {row.similarity_score != null ? row.similarity_score.toFixed(3) : "—"} /{" "}
                        {row.threshold_used != null ? row.threshold_used.toFixed(2) : "—"}
                      </td>
                      <td>
                        {row.manual_verified ? (
                          <span className="pdd-pill pdd-pill-ok">Manual ({row.verified_by || "admin"})</span>
                        ) : (
                          <span className="pdd-text-muted">Auto</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
                {identifications.length === 0 && (
                  <tr>
                    <td colSpan="8" style={{ textAlign: "center", padding: 24 }}>
                      No identification events recorded yet. Start a live scan or upload media in Detection Lab.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Edit Modal */}
      {editTarget && (
        <div className="pdd-modal-backdrop" onClick={() => setEditTarget(null)}>
          <div className="pdd-modal" onClick={e => e.stopPropagation()}>
            <div className="pdd-modal-head">
              <div>
                <h4>Edit Employee {editTarget.employee_id}</h4>
              </div>
              <button type="button" onClick={() => setEditTarget(null)}>Close</button>
            </div>
            <form onSubmit={saveEdit} className="sg-emp-form">
              <div className="sg-form-grid">
                <label>
                  <span>Full Name *</span>
                  <input required value={editTarget.full_name} onChange={e => setEditTarget(p => ({ ...p, full_name: e.target.value }))} />
                </label>
                <label>
                  <span>Job Role</span>
                  <select value={editTarget.job_role} onChange={e => setEditTarget(p => ({ ...p, job_role: e.target.value }))}>
                    {ROLE_OPTIONS.map(r => <option key={r} value={r}>{r}</option>)}
                  </select>
                </label>
                <label>
                  <span>Department</span>
                  <input value={editTarget.department} onChange={e => setEditTarget(p => ({ ...p, department: e.target.value }))} />
                </label>
                <label>
                  <span>Contact Number</span>
                  <input value={editTarget.contact_number} onChange={e => setEditTarget(p => ({ ...p, contact_number: e.target.value }))} />
                </label>
                <label>
                  <span>Email ID</span>
                  <input type="email" value={editTarget.email} onChange={e => setEditTarget(p => ({ ...p, email: e.target.value }))} />
                </label>
                <label>
                  <span>Assigned Work Area</span>
                  <input value={editTarget.assigned_work_area} onChange={e => setEditTarget(p => ({ ...p, assigned_work_area: e.target.value }))} />
                </label>
                <label>
                  <span>Assigned Camera</span>
                  <input value={editTarget.assigned_camera} onChange={e => setEditTarget(p => ({ ...p, assigned_camera: e.target.value }))} />
                </label>
                <label>
                  <span>Shift Timing</span>
                  <input value={editTarget.shift_timing} onChange={e => setEditTarget(p => ({ ...p, shift_timing: e.target.value }))} />
                </label>
                <label>
                  <span>Status</span>
                  <select value={editTarget.status} onChange={e => setEditTarget(p => ({ ...p, status: e.target.value }))}>
                    <option value="active">Active</option>
                    <option value="inactive">Inactive</option>
                  </select>
                </label>
              </div>
              <div className="row">
                <button type="submit" disabled={busy}>{busy ? "Saving…" : "Save Changes"}</button>
                <button type="button" onClick={() => setEditTarget(null)}>Cancel</button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Photo / Face Re-Enrollment Modal */}
      {photoTarget && (
        <div className="pdd-modal-backdrop" onClick={() => setPhotoTarget(null)}>
          <div className="pdd-modal pdd-modal-sm" onClick={e => e.stopPropagation()}>
            <div className="pdd-modal-head">
              <div><h4>Enroll / Update Face — {photoTarget.employee_id}</h4></div>
              <button type="button" onClick={() => setPhotoTarget(null)}>Close</button>
            </div>
            <form onSubmit={submitNewPhoto} className="pdd-assign-form">
              <label>
                <span>Select Clear Front-Facing Photo</span>
                <input type="file" required accept="image/jpeg,image/png,image/webp" onChange={e => setPhotoFile(e.target.files?.[0] || null)} />
              </label>
              <label className="sg-consent-box">
                <input type="checkbox" checked={photoConsent} onChange={e => setPhotoConsent(e.target.checked)} />
                <span>I confirm explicit employee consent to generate and store an encrypted facial reference template.</span>
              </label>
              <div className="row">
                <button type="submit" disabled={busy}>{busy ? "Processing…" : "Save Photo & Template"}</button>
                <button type="button" onClick={() => setPhotoTarget(null)}>Cancel</button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Employee Detection History Modal */}
      {historyData && (
        <div className="pdd-modal-backdrop" onClick={() => setHistoryData(null)}>
          <div className="pdd-modal" onClick={e => e.stopPropagation()}>
            <div className="pdd-modal-head">
              <div>
                <h4>{historyData.employee.full_name} — Detection History</h4>
                <span className="pdd-id-tag">{historyData.employee.employee_id}</span>
                <span className="pdd-role-tag" style={{ marginLeft: 8 }}>{historyData.employee.job_role}</span>
              </div>
              <button type="button" onClick={() => setHistoryData(null)}>Close</button>
            </div>
            <p className="pdd-subtitle">
              {historyData.detections.length} PPE detection records &amp; {historyData.identifications.length} identification events.
            </p>
            <div className="pdd-table-wrap">
              <table className="pdd-table" style={{ minWidth: 680 }}>
                <thead>
                  <tr>
                    <th>Time</th>
                    <th>Snapshot</th>
                    <th>Camera</th>
                    <th>ID Status</th>
                    <th>Compliance</th>
                    <th>Violations</th>
                  </tr>
                </thead>
                <tbody>
                  {historyData.detections.map(d => (
                    <tr key={d.id}>
                      <td className="pdd-nowrap">{fmtTime(d.time)}</td>
                      <td>{d.image ? <img className="pdd-thumb" src={`${API}/outputs/${d.image}`} alt="Snap" /> : "—"}</td>
                      <td>{d.camera}</td>
                      <td><span className="pdd-pill pdd-pill-ok">{d.identification_status}</span></td>
                      <td>
                        <span className={`pdd-pill ${d.compliance_status === "Compliant" ? "pdd-pill-ok" : d.compliance_status === "Non-Compliant" ? "pdd-pill-bad" : "pdd-pill-unk"}`}>
                          {d.compliance_status}
                        </span>
                      </td>
                      <td>{d.violations?.length ? d.violations.join(", ") : "None"}</td>
                    </tr>
                  ))}
                  {historyData.detections.length === 0 && (
                    <tr><td colSpan="6" style={{ textAlign: "center", padding: 18 }}>No detections linked to this employee yet.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

export default function EmployeeManagement() {
  return (
    <>
      <h1>Employee Management &amp; Biometric Privacy</h1>
      <AdminGate title="Administrator Sign-In Required">
        <ManagementContent />
      </AdminGate>
    </>
  );
}
