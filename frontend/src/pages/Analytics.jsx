import { useState } from "react";
import { BarChart, Bar, LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer } from "recharts";
import useApi from "../hooks/useApi";
import { API } from "../services/api";
const demo = ["no-helmet", "no-vest", "fire", "no-helmet"].map((label, i) => ({ id: i, label, time: `2026-12-2${i}T10:00:00`, camera: "DEMO", conf: .8 }));
export default function Analytics() {
  const { data, error } = useApi("/incidents"), [from, setFrom] = useState(""), [cat, setCat] = useState("");
  const isDemo = data && !data.length, rows = (isDemo ? demo : data || []).filter(r => r.time >= from && (!cat || r.label === cat));
  const group = key => Object.entries(rows.reduce((o, r) => ({ ...o, [key(r)]: (o[key(r)] || 0) + 1 }), {})).map(([name, count]) => ({ name, count })).sort((a, b) => a.name.localeCompare(b.name));
  const csv = () => { const t = ["time,camera,label,confidence", ...rows.map(r => [r.time, r.camera, r.label, r.conf].map(v => `"${String(v).replace(/"/g, '""')}"`).join())].join("\n"); Object.assign(document.createElement("a"), { href: "data:text/csv," + encodeURIComponent(t), download: isDemo ? "demo-incidents.csv" : "incidents.csv" }).click(); };
  return <><h1>AI risk analytics</h1>{error && <p>{error}</p>}{isDemo && <p className="warn">DEMO MODE: sample data, because no incidents are stored yet.</p>}
    <div className="row"><input type="date" onChange={e => setFrom(e.target.value)} /><select onChange={e => setCat(e.target.value)}><option value="">All categories</option>{[...new Set((data || []).map(r => r.label))].map(l => <option key={l}>{l}</option>)}</select><button onClick={csv}>Export CSV</button><button onClick={() => print()}>Print or save PDF</button></div>
    <p>Rule-based summary: {rows.length} incidents. Most frequent: {group(r => r.label).sort((a, b) => b.count - a.count)[0]?.name || "none"}.</p>
    {[["By day", r => r.time.slice(0, 10), true], ["By month", r => r.time.slice(0, 7)], ["By category", r => r.label], ["By camera", r => r.camera]].map(([title, key, line]) => { const Chart = line ? LineChart : BarChart; return <div className="panel" key={title}><h3>{title}</h3><ResponsiveContainer height={220}><Chart data={group(key)}><XAxis dataKey="name" stroke="#32C8FF" /><YAxis allowDecimals={false} stroke="#32C8FF" /><Tooltip contentStyle={{ background: "#061326" }} />{line ? <Line dataKey="count" stroke="#00E5FF" /> : <Bar dataKey="count" fill="#147DFF" />}</Chart></ResponsiveContainer></div>; })}
    {!isDemo && <div className="row">{rows.slice(0, 12).map(r => <img className="thumb" key={r.id} src={`${API}/outputs/${r.image}`} alt={r.label} />)}</div>}</>;
}
