import { useCallback, useEffect, useState } from "react";
import { api, json } from "../services/api";

export default function AdminGate({ children, title = "Protected Administrator Area" }) {
  const [status, setStatus] = useState(null);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);

  const check = useCallback(async () => {
    try {
      const s = await api("/auth/admin/status");
      setStatus(s);
      setMsg("");
    } catch {
      setMsg("Unable to reach backend authentication service on port 8000.");
    }
  }, []);

  useEffect(() => {
    check();
  }, [check]);

  async function submit(e) {
    e.preventDefault();
    setMsg("");
    if (!status?.configured && password !== confirm) {
      setMsg("Passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      const path = status?.configured ? "/auth/admin/login" : "/auth/admin/setup";
      await api(path, json("POST", { password }));
      setPassword("");
      setConfirm("");
      await check();
    } catch (err) {
      setMsg(err.message || "Authentication failed.");
    } finally {
      setBusy(false);
    }
  }

  async function logout() {
    try {
      await api("/auth/admin/logout", { method: "POST" });
    } catch {
      // Ignore logout network error
    }
    await check();
  }

  if (!status) {
    return (
      <div className="panel sg-admin-gate">
        <p>{msg || "Checking administrator access…"}</p>
      </div>
    );
  }

  if (!status.authenticated) {
    const isSetup = !status.configured;
    return (
      <section className="panel sg-admin-gate">
        <div className="sg-admin-badge">BIOMETRIC SECURITY ACCESS</div>
        <h2>{isSetup ? "Initial Administrator Setup" : title}</h2>
        <p className="pdd-subtitle">
          {isSetup
            ? "Create an administrator password (minimum 6 characters) to protect employee records, photos, and encrypted facial reference templates."
            : "Sign in as an authorized administrator to manage employee records, consented photographs, and facial reference templates."}
        </p>
        <form className="sg-admin-form" onSubmit={submit}>
          <label>
            <span>{isSetup ? "New Administrator Password" : "Administrator Password"}</span>
            <input
              type="password"
              required
              minLength={isSetup ? 6 : 1}
              value={password}
              onChange={e => setPassword(e.target.value)}
              placeholder={isSetup ? "Create password (min 6 chars)" : "Enter admin password"}
            />
          </label>
          {isSetup && (
            <label>
              <span>Confirm Password</span>
              <input
                type="password"
                required
                minLength={6}
                value={confirm}
                onChange={e => setConfirm(e.target.value)}
                placeholder="Re-enter password"
              />
            </label>
          )}
          {msg && <p className="pdd-error" role="alert">{msg}</p>}
          <button type="submit" disabled={busy}>
            {busy ? "Verifying…" : isSetup ? "Configure & Unlock" : "Unlock Admin Access"}
          </button>
        </form>
      </section>
    );
  }

  return (
    <>
      <div className="sg-admin-bar">
        <span className="pdd-pill pdd-pill-ok">Authorized Admin Session Active</span>
        <button type="button" className="pdd-mini-btn" style={{ flex: "0 0 auto" }} onClick={logout}>
          Lock / Sign Out
        </button>
      </div>
      {children}
    </>
  );
}
