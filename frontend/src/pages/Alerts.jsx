import { useState } from "react";
import useApi from "../hooks/useApi";
import { API, api, settings } from "../services/api";
export default function Alerts() {
  const { data, error, load } = useApi("/incidents", 3000), [s, setS] = useState(settings), [contact, setContact] = useState(localStorage.getItem("sgc") || "");
  const set = (k, v) => { const n = { ...s, [k]: v }; setS(n); localStorage.setItem("sg", JSON.stringify(n)); };
  return <><h1>Emergency alerts</h1><p>{error}</p>
    <div className="panel row"><label>Confidence {s.conf}<input type="range" min=".1" max=".9" step=".05" value={s.conf} onChange={e => set("conf", +e.target.value)} /></label>
      <label>Cooldown (seconds)<input type="number" min="0" value={s.cooldown} onChange={e => set("cooldown", +e.target.value)} /></label>
      {["sound", "voice"].map(k => <label key={k}><input type="checkbox" checked={s[k]} onChange={e => set(k, e.target.checked)} />{k}</label>)}
      <input placeholder="Emergency contact number" value={contact} onChange={e => { setContact(e.target.value); localStorage.setItem("sgc", e.target.value); }} />{contact && <a className="btn" href={"tel:" + contact}>Call contact</a>}</div>
    <div className="panel"><h3>Safety checklist</h3>{["Helmets and vests checked", "Restricted zones barricaded", "Fire extinguishers accessible"].map(t => <label key={t}><input type="checkbox" />{t}</label>)}</div>
    {data?.map(i => <div className={"panel row" + (i.ack ? "" : " alert")} key={i.id}><img className="thumb" src={`${API}/outputs/${i.image}`} alt="Evidence" /><div><b>{i.label.toUpperCase()}</b><p>{i.camera}, {Math.round(i.conf * 100)}% confidence, {i.time.replace("T", " ")}</p><p>Immediate safety inspection recommended.</p></div>
      {i.ack ? <span>Acknowledged</span> : <button onClick={() => api(`/incidents/${i.id}/ack`, { method: "POST" }).then(load)}>Acknowledge</button>}</div>)}
    {data && !data.length && <p>No alerts. Violations found during scans appear here.</p>}</>;
}
