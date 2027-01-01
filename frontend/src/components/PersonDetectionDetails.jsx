import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { API, api, json } from "../services/api";

function fmtTime(t) {
  if (!t) return "—";
  return String(t).replace("T", " ");
}

function statusKey(val) {
  if (val === "Detected" || val === "Compliant" || val === "Verified Match" || val === "Manually Verified") return "ok";
  if (val === "Not Detected" || val === "Non-Compliant") return "bad";
  return "unk";
}

function formatViolationLabel(v) {
  return String(v || "")
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, c => c.toUpperCase());
}

function StatusPill({ value, labelPrefix }) {
  const cls = statusKey(value);
  return (
    <span className={`pdd-pill pdd-pill-${cls}`}>
      {labelPrefix ? <strong>{labelPrefix}:</strong> : null}{" "}
      <span>{value || "Unknown"}</span>
    </span>
  );
}

function IdStatusBadge({ status, confidence }) {
  const isVerified = status === "Verified Match" || status === "Manually Verified";
  const isUncertain = status === "Uncertain Match";
  const cls = isVerified ? "ok" : isUncertain ? "unk" : "bad";
  const pct = confidence != null && confidence > 0 ? Math.round(confidence * 100) : null;
  return (
    <div className="pdd-cell-stack">
      <span className={`pdd-pill pdd-pill-${cls}`}>
        {isUncertain ? "Unknown — Needs Verification" : status || "Unknown Person"}
      </span>
      {pct != null && (
        <div className="sg-match-bar" title={`Face match confidence: ${pct}%`}>
          <div className={`sg-match-fill sg-match-${cls}`} style={{ width: `${Math.min(100, pct)}%` }} />
          <span>{pct}%</span>
        </div>
      )}
    </div>
  );
}

function PersonPhoto({ card, adminAuth, className, onClick, alt }) {
  const [stage, setStage] = useState("emp");
  useEffect(() => {
    setStage(adminAuth && card.is_identified && card.has_employee_photo ? "emp" : "snap");
  }, [adminAuth, card.employee_id, card.has_employee_photo, card.image, card.is_identified]);

  if (stage === "emp" && card.employee_id) {
    return (
      <img
        src={`${API}/employees/${encodeURIComponent(card.employee_id)}/photo`}
        alt={alt}
        className={className}
        loading="lazy"
        onError={() => setStage("snap")}
        onClick={onClick}
      />
    );
  }
  if (stage === "snap" && card.image) {
    return (
      <img
        src={`${API}/outputs/${card.image}`}
        alt={alt}
        className={className}
        loading="lazy"
        onError={() => setStage("none")}
        onClick={onClick}
      />
    );
  }
  return (
    <div className={`pdd-img-fallback ${className || ""}`} aria-label={alt}>
      <span>NO SNAPSHOT</span>
    </div>
  );
}

function SnapshotImg({ filename, alt, className, onClick }) {
  const [failed, setFailed] = useState(false);
  if (!filename || failed) {
    return (
      <div className={`pdd-img-fallback ${className || ""}`} aria-label={alt}>
        <span>NO SNAPSHOT</span>
      </div>
    );
  }
  return (
    <img
      src={`${API}/outputs/${filename}`}
      alt={alt}
      className={className}
      loading="lazy"
      onError={() => setFailed(true)}
      onClick={onClick}
    />
  );
}

export default function PersonDetectionDetails() {
  const [data, setData] = useState(null);
  const [directory, setDirectory] = useState([]);
  const [adminAuth, setAdminAuth] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const [search, setSearch] = useState("");
  const [role, setRole] = useState("");
  const [camera, setCamera] = useState("");
  const [status, setStatus] = useState("");
  const [date, setDate] = useState("");

  const [previewItem, setPreviewItem] = useState(null);
  const [verifyTarget, setVerifyTarget] = useState(null);
  const [verifyForm, setVerifyForm] = useState({ employee_id: "", notes: "" });
  const [verifyMsg, setVerifyMsg] = useState("");
  const [verifyBusy, setVerifyBusy] = useState(false);

  const queryString = useMemo(() => {
    const p = new URLSearchParams();
    if (search.trim()) p.set("search", search.trim());
    if (role) p.set("role", role);
    if (camera) p.set("camera", camera);
    if (status) p.set("status", status);
    if (date) p.set("date", date);
    return p.toString();
  }, [search, role, camera, status, date]);

  const load = useCallback(async () => {
    try {
      const path = "/detections/people" + (queryString ? `?${queryString}` : "");
      const res = await api(path);
      setData(res);
      setError("");
    } catch {
      setError("Unable to load person detection details. Ensure backend is running on port 8000.");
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
    const timer = setInterval(load, 5000);
    return () => clearInterval(timer);
  }, [load]);

  useEffect(() => {
    loadMeta();
  }, [loadMeta]);

  const hasFilters = Boolean(search || role || camera || status || date);

  function clearFilters() {
    setSearch("");
    setRole("");
    setCamera("");
    setStatus("");
    setDate("");
  }

  function openVerify(item) {
    setVerifyTarget(item);
    setVerifyMsg("");
    setVerifyForm({
      employee_id: item.employee_id || (directory[0]?.employee_id || ""),
      notes: "",
    });
    loadMeta();
  }

  async function submitVerify(e) {
    e.preventDefault();
    if (!verifyTarget || !verifyForm.employee_id) {
      setVerifyMsg("Select a registered employee first.");
      return;
    }
    setVerifyBusy(true);
    setVerifyMsg("");
    try {
      await api(
        `/detections/people/${verifyTarget.id}/verify`,
        json("POST", {
          employee_id: verifyForm.employee_id,
          notes: verifyForm.notes.trim(),
        })
      );
      setVerifyTarget(null);
      await load();
    } catch (err) {
      setVerifyMsg(err.message || "Manual verification failed. Sign in as administrator on the Employees page first.");
    } finally {
      setVerifyBusy(false);
    }
  }

  const items = data?.items || [];
  const identifiedCards = data?.identified_cards || [];
  const unknownCards = data?.unknown_cards || [];
  const summary = data?.summary || {
    total_detections: 0,
    unique_persons: 0,
    identified_employees: 0,
    unknown_persons: 0,
    compliant: 0,
    non_compliant: 0,
    unverified: 0,
  };
  const filters = data?.filters || { roles: [], cameras: [], dates: [] };

  function renderCard(card) {
    const cls = statusKey(card.compliance_status);
    const displayName = card.is_identified ? card.person_name : "Unknown Person";
    const latestRow =
      items.find(i => i.id === card.latest_detection_id) ||
      items.find(i => (card.is_identified ? i.employee_id === card.employee_id : i.person_id === card.person_id));

    return (
      <article className={`pdd-card pdd-card-${cls} ${card.is_identified ? "sg-card-identified" : ""}`} key={card.card_key || card.person_id}>
        <div className="pdd-card-media">
          <PersonPhoto
            card={card}
            adminAuth={adminAuth}
            alt={`Photo for ${displayName}`}
            className="pdd-card-img"
            onClick={() => latestRow && setPreviewItem(latestRow)}
          />
          <span className={`pdd-card-status pdd-pill pdd-pill-${cls}`}>
            {card.compliance_status}
          </span>
          <span className={`sg-card-id-badge pdd-pill ${card.is_identified ? "pdd-pill-ok" : card.identification_status === "Uncertain Match" ? "pdd-pill-unk" : "pdd-pill-bad"}`}>
            {card.is_identified
              ? card.identification_status
              : card.identification_status === "Uncertain Match"
              ? "Needs Verification"
              : "Unknown Person"}
          </span>
        </div>
        <div className="pdd-card-body">
          <div className="pdd-card-top">
            <div>
              <h5 className="pdd-card-name">{displayName}</h5>
              <span className="pdd-id-tag">{card.employee_id || card.person_id}</span>
            </div>
            <div className="pdd-cell-stack" style={{ alignItems: "flex-end" }}>
              <span className="pdd-role-tag">{card.role || "Unknown"}</span>
              {card.department && card.department !== "Unknown" && (
                <span className="pdd-small pdd-text-muted">{card.department}</span>
              )}
            </div>
          </div>

          {card.match_confidence != null && card.match_confidence > 0 && (
            <div className="sg-card-conf-row">
              <span className="pdd-label" style={{ margin: 0 }}>Face Match</span>
              <div className="sg-match-bar" style={{ flex: 1 }}>
                <div
                  className={`sg-match-fill sg-match-${card.is_identified ? "ok" : "unk"}`}
                  style={{ width: `${Math.min(100, Math.round(card.match_confidence * 100))}%` }}
                />
                <span>{Math.round(card.match_confidence * 100)}%</span>
              </div>
            </div>
          )}

          <div className="pdd-card-stats">
            <div>
              <span className="pdd-label">Violations</span>
              <b className={card.violation_count > 0 ? "pdd-text-bad" : "pdd-text-ok"}>
                {card.violation_count}
              </b>
            </div>
            <div>
              <span className="pdd-label">Camera</span>
              <b>{card.camera}</b>
            </div>
          </div>

          <div className="pdd-chip-row">
            <StatusPill labelPrefix="H" value={card.helmet_status} />
            <StatusPill labelPrefix="V" value={card.vest_status} />
            <StatusPill labelPrefix="G" value={card.gloves_status} />
            <StatusPill labelPrefix="B" value={card.boots_status} />
          </div>

          <div className="pdd-card-missing">
            <span className="pdd-label">Missing Safety Equipment</span>
            {card.missing_equipment?.length > 0 ? (
              <div className="pdd-chip-row">
                {card.missing_equipment.map(m => (
                  <span key={m} className="pdd-chip pdd-chip-bad">
                    {m}
                  </span>
                ))}
              </div>
            ) : card.compliance_status === "Compliant" ? (
              <span className="pdd-text-ok">None — PPE detected</span>
            ) : (
              <span className="pdd-text-muted">Not confirmed in frame</span>
            )}
          </div>

          <div className="pdd-card-footer">
            <span className="pdd-last-seen">
              Last detected: {fmtTime(card.last_detected)}
            </span>
            <div className="pdd-card-actions">
              {latestRow && (
                <button type="button" className="pdd-mini-btn" onClick={() => setPreviewItem(latestRow)}>
                  Details
                </button>
              )}
              {latestRow && (
                <button type="button" className="pdd-mini-btn" onClick={() => openVerify(latestRow)}>
                  {card.is_identified ? "Re-verify" : "Manual Verify"}
                </button>
              )}
            </div>
          </div>
        </div>
      </article>
    );
  }

  return (
    <section className="panel pdd-section" aria-label="Person Detection Details">
      <div className="pdd-header">
        <div>
          <h3 className="pdd-title">Person Detection &amp; Employee Identification Details</h3>
          <p className="pdd-subtitle">
            Combined YOLOv8 PPE compliance + consented YuNet/SFace employee identification. Unverified or low-confidence faces are always shown as &quot;Unknown Person&quot;.
          </p>
        </div>
        <div className="pdd-summary-pills">
          <span className="pdd-metric"><b>{summary.total_detections}</b> Records</span>
          <span className="pdd-metric pdd-metric-ok"><b>{summary.identified_employees}</b> Identified</span>
          <span className="pdd-metric pdd-metric-unk"><b>{summary.unknown_persons}</b> Unknown</span>
          <span className="pdd-metric pdd-metric-ok"><b>{summary.compliant}</b> Compliant</span>
          <span className="pdd-metric pdd-metric-bad"><b>{summary.non_compliant}</b> Non-Compliant</span>
          <button type="button" className="pdd-refresh-btn" onClick={load}>
            Refresh
          </button>
        </div>
      </div>

      {/* Search & Filters */}
      <div className="pdd-filters">
        <input
          type="search"
          aria-label="Search by employee name, ID, or department"
          placeholder="Search by employee name, ID, or department…"
          value={search}
          onChange={e => setSearch(e.target.value)}
          className="pdd-search"
        />

        <select aria-label="Filter by role" value={role} onChange={e => setRole(e.target.value)}>
          <option value="">All Roles</option>
          {filters.roles.map(r => (
            <option key={r} value={r}>{r}</option>
          ))}
        </select>

        <select aria-label="Filter by camera" value={camera} onChange={e => setCamera(e.target.value)}>
          <option value="">All Cameras</option>
          {filters.cameras.map(c => (
            <option key={c} value={c}>{c}</option>
          ))}
        </select>

        <select aria-label="Filter by compliance status" value={status} onChange={e => setStatus(e.target.value)}>
          <option value="">All Statuses</option>
          <option value="Compliant">Compliant</option>
          <option value="Non-Compliant">Non-Compliant</option>
          <option value="Unverified">Unverified</option>
        </select>

        <input type="date" aria-label="Filter by date" value={date} onChange={e => setDate(e.target.value)} />

        {hasFilters && (
          <button type="button" className="pdd-clear-btn" onClick={clearFilters}>
            Clear Filters
          </button>
        )}
      </div>

      {error && <p className="pdd-error" role="alert">{error}</p>}
      {loading && !data && <p className="pdd-empty">Loading person detection records…</p>}

      {!loading && !error && items.length === 0 && (
        <div className="pdd-empty-box">
          <p>
            {hasFilters
              ? "No detections match your search or filter criteria."
              : "No person detections recorded yet. Start a live scan or upload media in Detection Lab."}
          </p>
          {hasFilters && <button type="button" onClick={clearFilters}>Reset Filters</button>}
        </div>
      )}

      {/* Identified Employee Cards */}
      {identifiedCards.length > 0 && (
        <div className="pdd-block">
          <h4 className="pdd-subheading">Identified Employee Cards ({identifiedCards.length})</h4>
          <div className="pdd-cards">{identifiedCards.map(renderCard)}</div>
        </div>
      )}

      {/* Unknown Person Cards */}
      {unknownCards.length > 0 && (
        <div className="pdd-block">
          <h4 className="pdd-subheading">Unknown Person Cards ({unknownCards.length})</h4>
          <div className="pdd-cards">{unknownCards.map(renderCard)}</div>
        </div>
      )}

      {/* Complete Detection Table */}
      {items.length > 0 && (
        <div className="pdd-block">
          <h4 className="pdd-subheading">Person Detection Details Table</h4>
          <div className="pdd-table-wrap">
            <table className="pdd-table">
              <thead>
                <tr>
                  <th>Employee / ID</th>
                  <th>Snapshot</th>
                  <th>Role &amp; Dept</th>
                  <th>Identification</th>
                  <th>Camera</th>
                  <th>Date &amp; Time</th>
                  <th>Helmet</th>
                  <th>Safety Vest</th>
                  <th>Other PPE</th>
                  <th>Compliance</th>
                  <th>Detected Violations</th>
                  <th>YOLO Conf</th>
                </tr>
              </thead>
              <tbody>
                {items.map(row => {
                  const otherEntries = Object.entries(row.other_ppe || {});
                  const pct = Math.round((row.confidence || 0) * 100);
                  const cls = statusKey(row.compliance_status);
                  const isIdentified = Boolean(row.employee_id);
                  return (
                    <tr key={row.id} className={`pdd-row-${cls}`}>
                      <td>
                        <div className="pdd-cell-stack">
                          <span className={isIdentified ? "pdd-name" : "pdd-text-muted"}>
                            {isIdentified ? row.person_name : "Unknown Person"}
                          </span>
                          <span className="pdd-id-tag">{row.employee_id || row.person_id}</span>
                          <button type="button" className="pdd-link-btn" onClick={() => openVerify(row)}>
                            {isIdentified ? "Change ID" : "Manual Verify"}
                          </button>
                        </div>
                      </td>
                      <td>
                        <SnapshotImg
                          filename={row.image}
                          alt={`Detection ${row.person_id}`}
                          className="pdd-thumb"
                          onClick={() => setPreviewItem(row)}
                        />
                      </td>
                      <td>
                        <div className="pdd-cell-stack">
                          <span className="pdd-role-tag">{row.role || "Unknown"}</span>
                          <span className="pdd-small pdd-text-muted">{row.department || "Unknown"}</span>
                        </div>
                      </td>
                      <td>
                        <IdStatusBadge status={row.identification_status} confidence={row.match_confidence} />
                      </td>
                      <td>
                        <div className="pdd-cell-stack">
                          <b>{row.camera}</b>
                          {row.camera_id != null && (
                            <span className="pdd-text-muted pdd-small">CAM #{row.camera_id}</span>
                          )}
                        </div>
                      </td>
                      <td className="pdd-nowrap">{fmtTime(row.time)}</td>
                      <td><StatusPill value={row.helmet_status} /></td>
                      <td><StatusPill value={row.vest_status} /></td>
                      <td>
                        <div className="pdd-ppe-stack">
                          <StatusPill labelPrefix="Gloves" value={row.gloves_status} />
                          <StatusPill labelPrefix="Safety Shoes" value={row.boots_status} />
                          <StatusPill labelPrefix="Goggles" value={row.goggles_status} />
                          {otherEntries.map(([k, v]) => (
                            <StatusPill key={k} labelPrefix={k} value={v} />
                          ))}
                        </div>
                      </td>
                      <td><StatusPill value={row.compliance_status} /></td>
                      <td>
                        {row.violations?.length > 0 ? (
                          <div className="pdd-chip-row">
                            {row.violations.map(v => (
                              <span key={v} className="pdd-chip pdd-chip-bad">
                                {formatViolationLabel(v)}
                              </span>
                            ))}
                          </div>
                        ) : (
                          <span className="pdd-text-ok">None</span>
                        )}
                      </td>
                      <td>
                        <div className="pdd-conf">
                          <span>{pct}%</span>
                          <div className="pdd-conf-bar">
                            <div
                              className={`pdd-conf-fill pdd-conf-${cls}`}
                              style={{ width: `${Math.min(100, Math.max(0, pct))}%` }}
                            />
                          </div>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Snapshot & Full Breakdown Modal */}
      {previewItem && (
        <div className="pdd-modal-backdrop" role="dialog" aria-modal="true" onClick={() => setPreviewItem(null)}>
          <div className="pdd-modal" onClick={e => e.stopPropagation()}>
            <div className="pdd-modal-head">
              <div>
                <h4>{previewItem.employee_id ? previewItem.person_name : "Unknown Person"}</h4>
                <span className="pdd-id-tag">{previewItem.employee_id || previewItem.person_id}</span>
                <span className="pdd-role-tag" style={{ marginLeft: 8 }}>{previewItem.role || "Unknown"}</span>
                {previewItem.department && previewItem.department !== "Unknown" && (
                  <span className="pdd-text-muted" style={{ marginLeft: 8 }}>{previewItem.department}</span>
                )}
              </div>
              <button type="button" onClick={() => setPreviewItem(null)}>Close</button>
            </div>
            <div className="pdd-modal-grid">
              <div className="pdd-modal-media">
                <SnapshotImg filename={previewItem.image} alt={`Snapshot ${previewItem.person_id}`} className="pdd-modal-img" />
              </div>
              <div className="pdd-modal-info">
                <p><b>Identification:</b> <StatusPill value={previewItem.identification_status} /></p>
                {previewItem.match_confidence != null && previewItem.match_confidence > 0 && (
                  <p><b>Face Match Confidence:</b> {Math.round(previewItem.match_confidence * 100)}%</p>
                )}
                <p><b>Camera:</b> {previewItem.camera}{previewItem.camera_id != null ? ` (ID: ${previewItem.camera_id})` : ""}</p>
                <p><b>Detected At:</b> {fmtTime(previewItem.time)}</p>
                <p><b>YOLOv8 Confidence:</b> {Math.round((previewItem.confidence || 0) * 100)}%</p>
                <p><b>Safety Compliance:</b> <StatusPill value={previewItem.compliance_status} /></p>
                <div className="pdd-breakdown">
                  <h5>PPE Detection Breakdown</h5>
                  <ul>
                    <li><span>Helmet</span><StatusPill value={previewItem.helmet_status} /></li>
                    <li><span>Safety Vest</span><StatusPill value={previewItem.vest_status} /></li>
                    <li><span>Gloves</span><StatusPill value={previewItem.gloves_status} /></li>
                    <li><span>Safety Shoes</span><StatusPill value={previewItem.boots_status} /></li>
                    <li><span>Goggles</span><StatusPill value={previewItem.goggles_status} /></li>
                    {Object.entries(previewItem.other_ppe || {}).map(([k, v]) => (
                      <li key={k}><span>{k}</span><StatusPill value={v} /></li>
                    ))}
                  </ul>
                </div>
                <div className="pdd-breakdown">
                  <h5>Detected Violations ({previewItem.violations?.length || 0})</h5>
                  {previewItem.violations?.length > 0 ? (
                    <div className="pdd-chip-row">
                      {previewItem.violations.map(v => (
                        <span key={v} className="pdd-chip pdd-chip-bad">{formatViolationLabel(v)}</span>
                      ))}
                    </div>
                  ) : (
                    <span className="pdd-text-ok">No violations detected.</span>
                  )}
                </div>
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
              Manually link detection #{verifyTarget.id} to a registered employee. Requires an authorized administrator session.
            </p>
            {!adminAuth && (
              <p className="pdd-error">
                You are not signed in as administrator.{" "}
                <Link to="/employees" style={{ color: "#00E5FF" }}>Open Employees page to sign in</Link>.
              </p>
            )}
            <form className="pdd-assign-form" onSubmit={submitVerify}>
              <label>
                <span>Select Registered Employee</span>
                <select
                  required
                  value={verifyForm.employee_id}
                  onChange={e => setVerifyForm(f => ({ ...f, employee_id: e.target.value }))}
                >
                  <option value="">-- Choose employee --</option>
                  {directory.map(emp => (
                    <option key={emp.employee_id} value={emp.employee_id}>
                      {emp.employee_id} — {emp.full_name} ({emp.job_role}, {emp.department})
                    </option>
                  ))}
                </select>
              </label>
              {directory.length === 0 && (
                <p className="pdd-text-muted">
                  No employees registered yet.{" "}
                  <Link to="/employees/register" style={{ color: "#00E5FF" }}>Register an employee</Link>.
                </p>
              )}
              <label>
                <span>Verification Notes (optional)</span>
                <input
                  value={verifyForm.notes}
                  onChange={e => setVerifyForm(f => ({ ...f, notes: e.target.value }))}
                  placeholder="e.g. Verified visually by supervisor"
                />
              </label>
              {verifyMsg && <p className="pdd-error">{verifyMsg}</p>}
              <div className="row">
                <button type="submit" disabled={verifyBusy || !directory.length}>
                  {verifyBusy ? "Verifying…" : "Confirm Verified Identity"}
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
