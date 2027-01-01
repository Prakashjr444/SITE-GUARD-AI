import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { API, api, json } from "../services/api";

function fmtTime(t) {
  if (!t) return "—";
  return String(t).replace("T", " ");
}

function fmtDur(sec) {
  const s = Math.max(0, Math.round(Number(sec) || 0));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return m > 0 ? `${m}m ${rem}s` : `${rem}s`;
}

function ppeClass(val) {
  if (val === "DETECTED") return "esr-ok";
  if (val === "NOT DETECTED") return "esr-bad";
  return "esr-unk";
}

function compClass(val) {
  if (val === "COMPLIANT") return "esr-comp-ok";
  if (val === "NON-COMPLIANT") return "esr-comp-bad";
  return "esr-comp-unk";
}

function ReportPhoto({ report, adminAuth, className, onClick }) {
  const [stage, setStage] = useState("emp");
  useEffect(() => {
    setStage(adminAuth && report.is_identified && report.has_employee_photo ? "emp" : "snap");
  }, [adminAuth, report.employee_id, report.has_employee_photo, report.snapshot_image, report.is_identified]);

  if (stage === "emp" && report.employee_id) {
    return (
      <img
        src={`${API}/employees/${encodeURIComponent(report.employee_id)}/photo`}
        alt={report.employee_name}
        className={className}
        loading="lazy"
        onError={() => setStage("snap")}
        onClick={onClick}
      />
    );
  }
  if (stage === "snap" && report.snapshot_image) {
    return (
      <img
        src={`${API}/outputs/${report.snapshot_image}`}
        alt={report.employee_name}
        className={className}
        loading="lazy"
        onError={() => setStage("none")}
        onClick={onClick}
      />
    );
  }
  return (
    <div className={`pdd-img-fallback ${className || ""}`}>
      <span>NO PHOTO</span>
    </div>
  );
}

export default function EmployeeSafetyScanReport() {
  const [data, setData] = useState(null);
  const [directory, setDirectory] = useState([]);
  const [adminAuth, setAdminAuth] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const [search, setSearch] = useState("");
  const [date, setDate] = useState("");
  const [status, setStatus] = useState("");
  const [sessionId, setSessionId] = useState("");
  const [camera, setCamera] = useState("");

  const [detailItem, setDetailItem] = useState(null);
  const [verifyTarget, setVerifyTarget] = useState(null);
  const [verifyEmpId, setVerifyEmpId] = useState("");
  const [verifyMsg, setVerifyMsg] = useState("");
  const [verifyBusy, setVerifyBusy] = useState(false);

  const queryString = useMemo(() => {
    const p = new URLSearchParams();
    if (search.trim()) p.set("search", search.trim());
    if (date) p.set("date", date);
    if (status) p.set("status", status);
    if (sessionId) p.set("session_id", sessionId);
    if (camera) p.set("camera", camera);
    return p.toString();
  }, [search, date, status, sessionId, camera]);

  const load = useCallback(async () => {
    try {
      const path = "/scan-reports" + (queryString ? `?${queryString}` : "");
      const res = await api(path);
      setData(res);
      setError("");
    } catch {
      setError("Unable to load employee safety scan reports. Ensure backend is running on port 8000.");
    } finally {
      setLoading(false);
    }
  }, [queryString]);

  const loadMeta = useCallback(async () => {
    try {
      const [dir, auth] = await Promise.all([
        api("/employees/directory").catch(() => []),
        api("/auth/admin/status").catch(() => ({ authenticated: false })),
      ]);
      setDirectory(Array.isArray(dir) ? dir : []);
      setAdminAuth(Boolean(auth?.authenticated));
    } catch {
      // Non-blocking
    }
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, 6000);
    return () => clearInterval(t);
  }, [load]);

  useEffect(() => {
    loadMeta();
  }, [loadMeta]);

  const hasFilters = Boolean(search || date || status || sessionId || camera);

  function clearFilters() {
    setSearch("");
    setDate("");
    setStatus("");
    setSessionId("");
    setCamera("");
  }

  function openVerify(report) {
    setVerifyTarget(report);
    setVerifyEmpId(report.employee_id || directory[0]?.employee_id || "");
    setVerifyMsg("");
    loadMeta();
  }

  async function submitVerify(e) {
    e.preventDefault();
    if (!verifyTarget || !verifyEmpId) {
      setVerifyMsg("Select a registered employee first.");
      return;
    }
    setVerifyBusy(true);
    setVerifyMsg("");
    try {
      await api(`/scan-reports/${verifyTarget.id}/verify`, json("POST", { employee_id: verifyEmpId }));
      setVerifyTarget(null);
      await load();
    } catch (err) {
      setVerifyMsg(err.message || "Manual verification failed. Sign in as admin on the Employees page.");
    } finally {
      setVerifyBusy(false);
    }
  }

  async function deleteSession(sid) {
    if (!window.confirm(`Delete scan session ${sid} and its employee reports?`)) return;
    try {
      await api(`/scan-sessions/${encodeURIComponent(sid)}`, { method: "DELETE" });
      if (sessionId === sid) setSessionId("");
      await load();
    } catch (err) {
      setError(err.message || "Sign in as administrator to delete sessions.");
    }
  }

  const reports = data?.reports || [];
  const sessions = data?.sessions || [];
  const summary = data?.summary || {
    total_reports: 0,
    identified_reports: 0,
    unknown_reports: 0,
    compliant: 0,
    non_compliant: 0,
    unverified: 0,
  };
  const filters = data?.filters || { cameras: [] };

  return (
    <section className="panel pdd-section" aria-label="Employee Safety Scan Report">
      <div className="pdd-header">
        <div>
          <h3 className="pdd-title">EMPLOYEE SAFETY SCAN REPORT</h3>
          <p className="pdd-subtitle">
            One consolidated PPE compliance report per employee per live scanning session — no duplicate per-second cards.
          </p>
        </div>
        <div className="pdd-summary-pills">
          <span className="pdd-metric"><b>{sessions.length}</b> Sessions</span>
          <span className="pdd-metric"><b>{summary.total_reports}</b> Reports</span>
          <span className="pdd-metric pdd-metric-ok"><b>{summary.compliant}</b> COMPLIANT</span>
          <span className="pdd-metric pdd-metric-bad"><b>{summary.non_compliant}</b> NON-COMPLIANT</span>
          {summary.unverified > 0 && (
            <span className="pdd-metric pdd-metric-unk"><b>{summary.unverified}</b> UNVERIFIED</span>
          )}
          <button type="button" className="pdd-refresh-btn" onClick={load}>Refresh</button>
        </div>
      </div>

      {/* Search & Filter Controls */}
      <div className="pdd-filters">
        <input
          type="search"
          aria-label="Search by employee name or ID"
          placeholder="Search by employee name or ID…"
          value={search}
          onChange={e => setSearch(e.target.value)}
          className="pdd-search"
        />

        <select aria-label="Filter by scan session" value={sessionId} onChange={e => setSessionId(e.target.value)}>
          <option value="">All Scan Sessions</option>
          {sessions.map(s => (
            <option key={s.session_id} value={s.session_id}>
              {s.session_id} ({s.camera})
            </option>
          ))}
        </select>

        <select aria-label="Filter by camera" value={camera} onChange={e => setCamera(e.target.value)}>
          <option value="">All Cameras</option>
          {filters.cameras.map(c => (
            <option key={c} value={c}>{c}</option>
          ))}
        </select>

        <select aria-label="Filter by compliance status" value={status} onChange={e => setStatus(e.target.value)}>
          <option value="">All Compliance Statuses</option>
          <option value="COMPLIANT">COMPLIANT</option>
          <option value="NON-COMPLIANT">NON-COMPLIANT</option>
          <option value="UNVERIFIED">UNVERIFIED</option>
        </select>

        <input type="date" aria-label="Filter by date" value={date} onChange={e => setDate(e.target.value)} />

        {hasFilters && (
          <button type="button" className="pdd-clear-btn" onClick={clearFilters}>
            Clear Filters
          </button>
        )}
      </div>

      {error && <p className="pdd-error" role="alert">{error}</p>}
      {loading && !data && <p className="pdd-empty">Loading employee safety scan reports…</p>}

      {!loading && !error && reports.length === 0 && (
        <div className="pdd-empty-box">
          <p>
            {hasFilters
              ? "No employee safety reports match the selected filters."
              : "No completed scan sessions yet. Go to Detection Lab or Live Monitor, click Start Live Scan, and then click Stop Live Scan to generate a consolidated Employee Safety Scan Report."}
          </p>
          <div className="row" style={{ justifyContent: "center" }}>
            <Link className="btn" to="/lab">Open Detection Lab</Link>
            {hasFilters && <button type="button" onClick={clearFilters}>Reset Filters</button>}
          </div>
        </div>
      )}

      {/* Consolidated Employee Safety Report Cards */}
      {reports.length > 0 && (
        <div className="pdd-block">
          <h4 className="pdd-subheading">
            Consolidated Employee Report Cards ({reports.length})
          </h4>
          <div className="esr-report-cards">
            {reports.map(r => (
              <article className={`esr-report-card ${compClass(r.compliance_status)}`} key={r.id}>
                <div className="esr-report-media">
                  <ReportPhoto
                    report={r}
                    adminAuth={adminAuth}
                    className="esr-report-img"
                    onClick={() => setDetailItem(r)}
                  />
                  <span className={`esr-status-pill esr-corner-top ${compClass(r.compliance_status)}`}>
                    {r.compliance_status}
                  </span>
                  <span className={`pdd-pill esr-corner-bot ${r.is_identified ? "pdd-pill-ok" : r.identification_status === "Uncertain Match" ? "pdd-pill-unk" : "pdd-pill-bad"}`}>
                    {r.is_identified ? r.identification_status : r.identification_status === "Uncertain Match" ? "Needs Verification" : "Unknown Person"}
                  </span>
                </div>

                <div className="esr-report-body">
                  <div className="esr-report-idblock">
                    <div>
                      <div className="esr-field-line">
                        <span className="pdd-label">Employee Name</span>
                        <h5 className="esr-emp-name">{r.employee_name}</h5>
                      </div>
                      <div className="esr-meta-row">
                        <span className="pdd-id-tag">{r.employee_id || "UNVERIFIED"}</span>
                        <span className="pdd-role-tag">{r.job_role || "Unknown"}</span>
                        {r.department && r.department !== "Unknown" && (
                          <span className="pdd-small pdd-text-muted">{r.department}</span>
                        )}
                      </div>
                    </div>
                  </div>

                  <div className="esr-session-meta">
                    <div><span>Session ID</span><b className="pdd-mono">{r.session_id}</b></div>
                    <div><span>Camera</span><b>{r.camera}</b></div>
                    <div><span>Scan Start</span><b>{fmtTime(r.scan_start_time)}</b></div>
                    <div><span>Scan End</span><b>{r.scan_end_time ? fmtTime(r.scan_end_time) : "Active"}</b></div>
                    <div><span>Duration</span><b>{fmtDur(r.duration_seconds)}</b></div>
                    <div><span>Violations</span><b className={r.total_violations > 0 ? "pdd-text-bad" : "pdd-text-ok"}>{r.total_violations}</b></div>
                  </div>

                  <div className="esr-ppe-panel">
                    <span className="pdd-label">PPE Status</span>
                    <ul className="esr-ppe-list">
                      <li>
                        <span>Helmet</span>
                        <b className={`esr-ppe-tag ${ppeClass(r.helmet_status)}`}>{r.helmet_status}</b>
                      </li>
                      <li>
                        <span>Safety Vest</span>
                        <b className={`esr-ppe-tag ${ppeClass(r.vest_status)}`}>{r.vest_status}</b>
                      </li>
                      <li>
                        <span>Gloves</span>
                        <b className={`esr-ppe-tag ${ppeClass(r.gloves_status)}`}>{r.gloves_status}</b>
                      </li>
                      <li>
                        <span>Safety Shoes</span>
                        <b className={`esr-ppe-tag ${ppeClass(r.boots_status)}`}>{r.boots_status}</b>
                      </li>
                    </ul>
                  </div>

                  <div className="esr-missing-box">
                    <span className="pdd-label">Missing Equipment</span>
                    {r.missing_equipment?.length > 0 ? (
                      <div className="pdd-chip-row">
                        {r.missing_equipment.map(m => (
                          <span className="pdd-chip pdd-chip-bad" key={m}>{m}</span>
                        ))}
                      </div>
                    ) : r.compliance_status === "COMPLIANT" ? (
                      <span className="pdd-text-ok">None — All required PPE detected</span>
                    ) : (
                      <span className="pdd-text-muted">None confirmed missing</span>
                    )}
                  </div>

                  <div className={`esr-final-strip ${compClass(r.compliance_status)}`}>
                    <span>Final Compliance</span>
                    <strong>{r.compliance_status}</strong>
                  </div>

                  <div className="pdd-card-actions">
                    <button type="button" className="pdd-mini-btn" onClick={() => setDetailItem(r)}>
                      Full PPE Table
                    </button>
                    <button type="button" className="pdd-mini-btn" onClick={() => openVerify(r)}>
                      {r.is_identified ? "Change ID" : "Manual Verify"}
                    </button>
                  </div>
                </div>
              </article>
            ))}
          </div>
        </div>
      )}

      {/* Scan Session History Section */}
      <div className="pdd-block">
        <h4 className="pdd-subheading">Scan Session History ({sessions.length})</h4>
        {sessions.length > 0 ? (
          <div className="pdd-table-wrap">
            <table className="pdd-table" style={{ minWidth: 920 }}>
              <thead>
                <tr>
                  <th>Session ID</th>
                  <th>Camera</th>
                  <th>Start Time</th>
                  <th>End Time</th>
                  <th>Duration</th>
                  <th>Status</th>
                  <th>Identified</th>
                  <th>Unknown</th>
                  <th>Compliant</th>
                  <th>Non-Compliant</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {sessions.map(s => (
                  <tr key={s.session_id} className={sessionId === s.session_id ? "esr-row-selected" : ""}>
                    <td className="pdd-mono">{s.session_id}</td>
                    <td><b>{s.camera}</b></td>
                    <td className="pdd-nowrap">{fmtTime(s.start_time)}</td>
                    <td className="pdd-nowrap">{s.end_time ? fmtTime(s.end_time) : "—"}</td>
                    <td className="pdd-nowrap">{fmtDur(s.duration_seconds)}</td>
                    <td>
                      <span className={`pdd-pill ${s.status === "completed" ? "pdd-pill-ok" : "pdd-pill-unk"}`}>
                        {s.status.toUpperCase()}
                      </span>
                    </td>
                    <td>{s.total_employees}</td>
                    <td>{s.total_unknown}</td>
                    <td className="pdd-text-ok"><b>{s.compliant_count}</b></td>
                    <td className="pdd-text-bad"><b>{s.non_compliant_count}</b></td>
                    <td>
                      <div className="row" style={{ margin: 0, gap: 6 }}>
                        <button
                          type="button"
                          onClick={() => setSessionId(sessionId === s.session_id ? "" : s.session_id)}
                        >
                          {sessionId === s.session_id ? "Show All" : "View Report"}
                        </button>
                        {adminAuth && (
                          <button type="button" className="pdd-clear-btn" onClick={() => deleteSession(s.session_id)}>
                            Delete
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="pdd-text-muted">No scan sessions recorded yet.</p>
        )}
      </div>

      {/* Full PPE Table Modal */}
      {detailItem && (
        <div className="pdd-modal-backdrop" role="dialog" aria-modal="true" onClick={() => setDetailItem(null)}>
          <div className="pdd-modal" onClick={e => e.stopPropagation()}>
            <div className="pdd-modal-head">
              <div>
                <h4>{detailItem.employee_name} — Safety Scan Report</h4>
                <span className="pdd-id-tag">{detailItem.employee_id || "UNKNOWN"}</span>
                <span className="pdd-role-tag" style={{ marginLeft: 8 }}>{detailItem.job_role}</span>
                {detailItem.department !== "Unknown" && (
                  <span className="pdd-text-muted" style={{ marginLeft: 8 }}>{detailItem.department}</span>
                )}
              </div>
              <button type="button" onClick={() => setDetailItem(null)}>Close</button>
            </div>
            <div className="pdd-modal-grid">
              <div>
                <ReportPhoto report={detailItem} adminAuth={adminAuth} className="pdd-modal-img" />
              </div>
              <div>
                <p><b>Session ID:</b> <span className="pdd-mono">{detailItem.session_id}</span></p>
                <p><b>Camera:</b> {detailItem.camera}</p>
                <p><b>Scan Start:</b> {fmtTime(detailItem.scan_start_time)}</p>
                <p><b>Scan End:</b> {detailItem.scan_end_time ? fmtTime(detailItem.scan_end_time) : "Active"}</p>
                <p><b>Detection Duration:</b> {fmtDur(detailItem.duration_seconds)} ({detailItem.frames_detected} frames)</p>
                <table className="esr-detail-table">
                  <thead>
                    <tr>
                      <th>Safety Equipment</th>
                      <th>Detection Result</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[
                      ["Helmet", detailItem.helmet_status],
                      ["Safety Vest", detailItem.vest_status],
                      ["Gloves", detailItem.gloves_status],
                      ["Safety Shoes", detailItem.boots_status],
                      ["Goggles (optional)", detailItem.goggles_status],
                    ].map(([label, val]) => (
                      <tr key={label}>
                        <td>{label}</td>
                        <td><b className={`esr-ppe-tag ${ppeClass(val)}`}>{val}</b></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <div className={`esr-final-strip ${compClass(detailItem.compliance_status)}`} style={{ marginTop: 12 }}>
                  <span>Final Status</span>
                  <strong>{detailItem.compliance_status}</strong>
                </div>
                {detailItem.missing_equipment?.length > 0 && (
                  <p className="esr-missing-line" style={{ marginTop: 10 }}>
                    Missing Equipment: <b>{detailItem.missing_equipment.join(", ")}</b>
                  </p>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Manual Verification Modal */}
      {verifyTarget && (
        <div className="pdd-modal-backdrop" role="dialog" aria-modal="true" onClick={() => setVerifyTarget(null)}>
          <div className="pdd-modal pdd-modal-sm" onClick={e => e.stopPropagation()}>
            <div className="pdd-modal-head">
              <h4>Manual Employee Verification</h4>
              <button type="button" onClick={() => setVerifyTarget(null)}>Close</button>
            </div>
            <p className="pdd-subtitle">
              Assign this session report ({verifyTarget.session_id}) to a registered employee. If that employee already has a report in this session, records are merged automatically without creating duplicates.
            </p>
            {!adminAuth && (
              <p className="pdd-error">
                Administrator login required.{" "}
                <Link to="/employees" style={{ color: "#00E5FF" }}>Sign in on Employees page</Link>.
              </p>
            )}
            <form className="pdd-assign-form" onSubmit={submitVerify}>
              <label>
                <span>Select Registered Employee</span>
                <select required value={verifyEmpId} onChange={e => setVerifyEmpId(e.target.value)}>
                  <option value="">-- Choose employee --</option>
                  {directory.map(emp => (
                    <option key={emp.employee_id} value={emp.employee_id}>
                      {emp.employee_id} — {emp.full_name} ({emp.job_role}, {emp.department})
                    </option>
                  ))}
                </select>
              </label>
              {verifyMsg && <p className="pdd-error">{verifyMsg}</p>}
              <div className="row">
                <button type="submit" disabled={verifyBusy || !directory.length}>
                  {verifyBusy ? "Saving…" : "Confirm Identity"}
                </button>
                <button type="button" onClick={() => setVerifyTarget(null)}>Cancel</button>
              </div>
            </form>
          </div>
        </div>
      )}
    </section>
  );
}
