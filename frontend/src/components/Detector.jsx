import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { API, api, json, settings } from "../services/api";

const C = { danger: "#FF1744", safe: "#00FF9C", warning: "#FFB800" };

function ppeBadgeClass(val) {
  if (val === "DETECTED") return "esr-ok";
  if (val === "NOT DETECTED") return "esr-bad";
  return "esr-unk";
}

function compBadgeClass(val) {
  if (val === "COMPLIANT") return "esr-comp-ok";
  if (val === "NON-COMPLIANT") return "esr-comp-bad";
  return "esr-comp-unk";
}

function fmtDur(sec) {
  const s = Math.max(0, Math.round(Number(sec) || 0));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return m > 0 ? `${m}m ${rem}s` : `${rem}s`;
}

export default function Detector({ camera = "webcam", upload = true }) {
  const video = useRef(), stream = useRef(), ws = useRef(), timer = useRef(), box = useRef(), drag = useRef(), spoken = useRef(0);
  const activeSessionRef = useRef(null);
  const elapsedTimerRef = useRef(null);

  const [live, setLive] = useState(false), [media, setMedia] = useState(null), [res, setRes] = useState(null), [msg, setMsg] = useState("");
  const [devices, setDevices] = useState([]), [device, setDevice] = useState(""), [zone, setZone] = useState(""), [ai, setAi] = useState(true), [hide, setHide] = useState([]);
  const [activeSession, setActiveSession] = useState(null);
  const [elapsed, setElapsed] = useState(0);
  const [liveReports, setLiveReports] = useState([]);
  const [finalReport, setFinalReport] = useState(null);
  const [stopping, setStopping] = useState(false);

  const aiRef = useRef(true);
  aiRef.current = ai;

  function clearTimers() {
    clearTimeout(timer.current);
    clearInterval(elapsedTimerRef.current);
    elapsedTimerRef.current = null;
  }

  function cleanupStreamAndSocket() {
    clearTimers();
    if (ws.current) {
      ws.current.onclose = null;
      ws.current.close();
      ws.current = null;
    }
    stream.current?.getTracks().forEach(t => t.stop());
    stream.current = null;
    setLive(false);
    setRes(null);
  }

  async function stopAndFinalize(finalize = true) {
    const sid = activeSessionRef.current;
    activeSessionRef.current = null;
    cleanupStreamAndSocket();
    setActiveSession(null);

    if (finalize && sid) {
      setStopping(true);
      setMsg("Finalizing employee safety scan report…");
      try {
        const finalized = await api(`/scan-sessions/${encodeURIComponent(sid)}/stop`, { method: "POST" });
        setFinalReport(finalized);
        setLiveReports([]);
        setMsg(`Scan session ${sid} completed. Consolidated report saved to database.`);
      } catch (e) {
        setMsg(`Session ended (${sid}). ${e.message || ""}`);
      } finally {
        setStopping(false);
      }
    }
  }

  // Stop & finalize cleanly on unmount
  useEffect(() => {
    return () => {
      const sid = activeSessionRef.current;
      activeSessionRef.current = null;
      cleanupStreamAndSocket();
      if (sid) {
        fetch(`${API}/scan-sessions/${encodeURIComponent(sid)}/stop`, {
          method: "POST",
          credentials: "include",
          keepalive: true,
        }).catch(() => {});
      }
    };
  }, []);

  useEffect(() => () => { media && URL.revokeObjectURL(media.url); }, [media]);

  function warn(d) {
    const bad = d.find(x => x.severity === "danger"), s = settings();
    if (!bad || Date.now() - spoken.current < s.cooldown * 1000) return;
    spoken.current = Date.now();
    if (s.sound) new Audio("/sounds/alert.mp3").play().catch(() => {});
    if (s.voice) speechSynthesis.speak(new SpeechSynthesisUtterance("Safety alert: " + bad.label.replace("-", " ")));
  }

  async function start() {
    await stopAndFinalize(Boolean(activeSessionRef.current));
    setMedia(null);
    setFinalReport(null);
    setLiveReports([]);
    setElapsed(0);
    setMsg("Starting live scan session…");

    try {
      stream.current = await navigator.mediaDevices.getUserMedia({
        video: device ? { deviceId: { exact: device } } : { facingMode: "environment" },
      });
    } catch (e) {
      return setMsg("Camera unavailable: " + e.message + ". Allow camera access and try again.");
    }

    let session;
    try {
      session = await api("/scan-sessions/start", json("POST", { camera }));
    } catch (e) {
      cleanupStreamAndSocket();
      return setMsg("Could not start scan session on backend: " + e.message);
    }

    activeSessionRef.current = session.session_id;
    setActiveSession(session);
    const startMs = Date.now();
    elapsedTimerRef.current = setInterval(() => {
      setElapsed(Math.floor((Date.now() - startMs) / 1000));
    }, 1000);

    video.current.srcObject = stream.current;
    setLive(true);
    setMsg("");
    setDevices((await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === "videoinput"));

    const s = settings();
    const params = new URLSearchParams({
      conf: s.conf,
      cooldown: s.cooldown,
      camera,
      zone,
      session_id: session.session_id,
    });
    const sock = (ws.current = new WebSocket(API.replace("http", "ws") + "/ws?" + params));
    const canvas = document.createElement("canvas");
    const send = () => {
      const v = video.current;
      if (!aiRef.current || !v?.videoWidth) {
        setRes(null);
        timer.current = setTimeout(send, 300);
        return;
      }
      canvas.width = v.videoWidth;
      canvas.height = v.videoHeight;
      canvas.getContext("2d").drawImage(v, 0, 0);
      canvas.toBlob(b => sock.readyState === 1 && sock.send(b), "image/jpeg", 0.72);
    };
    let t = performance.now();
    sock.onopen = send;
    sock.onmessage = e => {
      const r = JSON.parse(e.data), n = performance.now();
      setRes(aiRef.current ? { ...r, fps: (1000 / (n - t)).toFixed(1) } : null);
      if (Array.isArray(r.session_reports)) {
        setLiveReports(r.session_reports);
      }
      t = n;
      warn(r.detections);
      timer.current = setTimeout(send, 180);
    };
    sock.onclose = () => {
      if (activeSessionRef.current) {
        stopAndFinalize(true);
        setMsg("Detection connection closed. Session report finalized.");
      }
    };
  }

  async function file(f) {
    if (!f) return;
    await stopAndFinalize(Boolean(activeSessionRef.current));
    setFinalReport(null);
    setMsg("Processing, please wait…");
    const isVideo = f.type.startsWith("video"), body = new FormData();
    body.append("file", f);
    setMedia({ url: URL.createObjectURL(f), isVideo });
    const s = settings();
    try {
      const r = await api(`/detect/${isVideo ? "video" : "image"}?${new URLSearchParams({ conf: s.conf, zone, camera })}`, { method: "POST", body });
      setRes(r);
      setMsg(isVideo ? `Done: ${r.frames} frames processed.` : "");
      if (!isVideo) warn(r.detections);
    } catch (e) {
      setMsg(e.message);
    }
  }

  function snapshot() {
    const v = video.current, c = document.createElement("canvas"), g = c.getContext("2d");
    c.width = v.videoWidth; c.height = v.videoHeight; g.drawImage(v, 0, 0); g.lineWidth = 3; g.font = "20px sans-serif";
    shown.forEach(d => { const [a, b, x, y] = d.box; g.strokeStyle = g.fillStyle = C[d.severity]; g.strokeRect(a, b, x - a, y - b); g.fillText(`${d.label} ${Math.round(d.conf * 100)}%`, a, Math.max(20, b - 6)); });
    Object.assign(document.createElement("a"), { href: c.toDataURL(), download: "evidence.png" }).click();
  }

  const point = e => { const r = box.current.getBoundingClientRect(); return [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height]; };
  const all = res?.detections || [], shown = all.filter(d => !hide.includes(d.label)), z = zone && zone.split(",").map(Number);
  const ids = res?.identifications || [];

  return (
    <div className="panel" onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); upload && file(e.dataTransfer.files[0]); }}>
      <div className="row">
        {live ? (
          <button type="button" className="esr-stop-btn" disabled={stopping} onClick={() => stopAndFinalize(true)}>
            {stopping ? "Finalizing…" : "Stop Live Scan"}
          </button>
        ) : (
          <button type="button" className="esr-start-btn" disabled={stopping} onClick={start}>
            Start Live Scan
          </button>
        )}
        {devices.length > 1 && (
          <select value={device} onChange={e => { setDevice(e.target.value); stopAndFinalize(true); }}>
            <option value="">Default camera</option>
            {devices.map(d => <option key={d.deviceId} value={d.deviceId}>{d.label}</option>)}
          </select>
        )}
        {upload && (
          <label className="btn">
            Upload media
            <input hidden type="file" accept="image/jpeg,image/png,video/*" onChange={e => { file(e.target.files[0]); e.target.value = ""; }} />
          </label>
        )}
        <button type="button" onClick={() => setAi(!ai)}>AI {ai ? "on" : "off"}</button>
        {live && <button type="button" onClick={snapshot}>Capture evidence</button>}
        {media && <button type="button" onClick={() => { setMedia(null); setRes(null); setMsg(""); }}>Clear</button>}
        {zone && <button type="button" onClick={() => { setZone(""); stopAndFinalize(true); }}>Remove zone</button>}
        <button type="button" onClick={e => e.currentTarget.closest(".panel").requestFullscreen?.()}>Full screen</button>
      </div>

      {activeSession && (
        <div className="esr-live-banner">
          <span className="esr-rec-dot" aria-hidden="true" />
          <strong>LIVE SCAN SESSION ACTIVE</strong>
          <span className="pdd-id-tag">{activeSession.session_id}</span>
          <span>Elapsed: <b>{fmtDur(elapsed)}</b></span>
          <span>Tracked People: <b>{liveReports.length}</b> (no duplicates)</span>
        </div>
      )}

      <div className="view">
        <div
          className="stage"
          ref={box}
          onPointerDown={e => { drag.current = point(e); }}
          onPointerUp={e => {
            if (!drag.current) return;
            const [a, b] = drag.current, [c, d] = point(e);
            drag.current = null;
            if (Math.abs(c - a) > 0.05) {
              setZone([Math.min(a, c), Math.min(b, d), Math.max(a, c), Math.max(b, d)].join());
              stopAndFinalize(true);
              setMsg("Zone set. Start the live scan or upload again.");
            }
          }}
        >
          <video ref={video} autoPlay muted playsInline style={{ display: live ? "block" : "none" }} />
          {media && (media.isVideo ? <video src={media.url} controls /> : <img src={media.url} draggable="false" alt="Original upload" />)}
          {res?.width && (
            <svg viewBox={`0 0 ${res.width} ${res.height}`} preserveAspectRatio="none">
              {shown.map((d, i) => {
                const [a, b, x, y] = d.box, f = res.width / 45;
                return (
                  <g key={i} fill={C[d.severity]}>
                    <rect x={a} y={b} width={x - a} height={y - b} fill="none" stroke={C[d.severity]} strokeWidth={f / 7} />
                    <text x={a} y={Math.max(f, b - 4)} fontSize={f}>{d.label.toUpperCase()} {Math.round(d.conf * 100)}%</text>
                  </g>
                );
              })}
              {ids.map((id, i) => {
                if (!id.face_box) return null;
                const [a, b, x, y] = id.face_box, f = res.width / 48;
                const isVerified = id.identification_status === "Verified Match";
                const isUncertain = id.identification_status === "Uncertain Match";
                const stroke = isVerified ? "#00E5FF" : isUncertain ? "#FFB800" : "#9ecae6";
                const lbl = isVerified
                  ? `${id.employee_name} (${id.employee_id}) ${Math.round((id.match_confidence || 0) * 100)}%`
                  : isUncertain
                  ? `UNKNOWN — VERIFY (${Math.round((id.match_confidence || 0) * 100)}%)`
                  : "UNKNOWN PERSON";
                return (
                  <g key={`face-${i}`} fill={stroke}>
                    <rect x={a} y={b} width={x - a} height={y - b} fill="none" stroke={stroke} strokeWidth={f / 7} strokeDasharray={isVerified ? undefined : `${f / 2},${f / 3}`} />
                    <text x={a} y={Math.min(res.height - 4, y + f)} fontSize={f * 0.9}>{lbl}</text>
                  </g>
                );
              })}
              {z && <rect x={z[0] * res.width} y={z[1] * res.height} width={(z[2] - z[0]) * res.width} height={(z[3] - z[1]) * res.height} fill="#ff174422" stroke="#FF1744" />}
            </svg>
          )}
        </div>
        {!live && !media && <p>Click <b>Start Live Scan</b> to begin a session{upload && ", or drop an image or video here"}. Drag across the picture to draw a restricted zone.</p>}
      </div>

      <p role="status">
        {msg} {live && `LIVE, ${res?.fps || "…"} detection FPS.`}{" "}
        {res?.detections && `${all.filter(d => d.label.toLowerCase() === "person").length} people in frame, ${all.filter(d => d.severity === "danger").length} active violations.`}
      </p>

      {/* Consolidated LIVE Session Cards (ONE card per employee, updated continuously) */}
      {live && liveReports.length > 0 && (
        <div className="esr-inline-block">
          <h4 className="pdd-subheading">Live Consolidated Session Tracking ({liveReports.length})</h4>
          <div className="esr-cards">
            {liveReports.map(r => (
              <article className={`esr-card ${compBadgeClass(r.compliance_status)}`} key={r.report_key}>
                <div className="esr-card-head">
                  {r.snapshot_image && <img src={`${API}/outputs/${r.snapshot_image}`} alt={r.employee_name} className="esr-mini-photo" />}
                  <div>
                    <strong>{r.employee_name}</strong>
                    <div className="pdd-id-tag">{r.employee_id || r.report_key}</div>
                    <div className="pdd-small pdd-text-muted">{r.job_role} • {r.department}</div>
                  </div>
                </div>
                <div className="esr-ppe-grid">
                  <div><span>Helmet</span><b className={ppeBadgeClass(r.helmet_status)}>{r.helmet_status}</b></div>
                  <div><span>Safety Vest</span><b className={ppeBadgeClass(r.vest_status)}>{r.vest_status}</b></div>
                  <div><span>Gloves</span><b className={ppeBadgeClass(r.gloves_status)}>{r.gloves_status}</b></div>
                  <div><span>Safety Shoes</span><b className={ppeBadgeClass(r.boots_status)}>{r.boots_status}</b></div>
                </div>
                <div className="esr-card-foot">
                  <span className="pdd-small pdd-text-muted">Frames: {r.frames_detected} • Duration: {fmtDur(r.duration_seconds)}</span>
                  <span className={`esr-status-pill ${compBadgeClass(r.compliance_status)}`}>{r.compliance_status}</span>
                </div>
              </article>
            ))}
          </div>
        </div>
      )}

      {/* Finalized Session Summary immediately after clicking Stop Live Scan */}
      {finalReport && (
        <div className="esr-final-box">
          <div className="esr-final-head">
            <div>
              <h3>Scan Session Finalized — {finalReport.session.session_id}</h3>
              <p className="pdd-subtitle">
                Camera: <b>{finalReport.session.camera}</b> • Duration: <b>{fmtDur(finalReport.session.duration_seconds)}</b> •
                {" "}{finalReport.reports.length} consolidated report(s) saved.
              </p>
            </div>
            <Link className="btn" to="/">View Full Report on Dashboard</Link>
          </div>
          {finalReport.reports.length > 0 ? (
            <div className="esr-cards">
              {finalReport.reports.map(r => (
                <article className={`esr-card ${compBadgeClass(r.compliance_status)}`} key={r.id}>
                  <div className="esr-card-head">
                    {r.snapshot_image && <img src={`${API}/outputs/${r.snapshot_image}`} alt={r.employee_name} className="esr-mini-photo" />}
                    <div>
                      <strong>{r.employee_name}</strong>
                      <div className="pdd-id-tag">{r.employee_id || "UNKNOWN"}</div>
                      <div className="pdd-small pdd-text-muted">{r.job_role} • {r.department}</div>
                    </div>
                  </div>
                  <div className="esr-ppe-grid">
                    <div><span>Helmet</span><b className={ppeBadgeClass(r.helmet_status)}>{r.helmet_status}</b></div>
                    <div><span>Safety Vest</span><b className={ppeBadgeClass(r.vest_status)}>{r.vest_status}</b></div>
                    <div><span>Gloves</span><b className={ppeBadgeClass(r.gloves_status)}>{r.gloves_status}</b></div>
                    <div><span>Safety Shoes</span><b className={ppeBadgeClass(r.boots_status)}>{r.boots_status}</b></div>
                  </div>
                  {r.missing_equipment?.length > 0 && (
                    <p className="pdd-small esr-missing-line">
                      Missing Equipment: <b>{r.missing_equipment.join(", ")}</b>
                    </p>
                  )}
                  <div className="esr-card-foot">
                    <span className="pdd-small pdd-text-muted">Violations: {r.total_violations} • {fmtDur(r.duration_seconds)}</span>
                    <span className={`esr-status-pill ${compBadgeClass(r.compliance_status)}`}>{r.compliance_status}</span>
                  </div>
                </article>
              ))}
            </div>
          ) : (
            <p className="pdd-text-muted">No person was detected during this scan session.</p>
          )}
        </div>
      )}

      <div className="row">
        {[...new Set(all.map(d => d.label))].map(l => (
          <button key={l} onClick={() => setHide(h => h.includes(l) ? h.filter(x => x !== l) : [...h, l])}>
            {hide.includes(l) ? "Show" : "Hide"} {l}
          </button>
        ))}
      </div>
      {res?.annotated && <a className="btn" href={res.annotated} download="annotated.jpg">Download annotated image</a>}
      {res?.url && <a className="btn" href={API + res.url} target="_blank" rel="noreferrer">Open annotated video</a>}
    </div>
  );
}
