import { Link } from "react-router-dom";
import useApi from "../hooks/useApi";
import HoloScene from "../three/HoloScene";
import EmployeeSafetyScanReport from "../components/EmployeeSafetyScanReport";
export default function Dashboard() {
  const { data: a, error } = useApi("/analytics"), { data: inc } = useApi("/incidents");
  const tilt = e => { const r = e.currentTarget.getBoundingClientRect(); e.currentTarget.style.setProperty("--x", (e.clientX - r.left) / r.width - .5); e.currentTarget.style.setProperty("--y", (e.clientY - r.top) / r.height - .5); };
  const open = inc?.filter(i => !i.ack).length;
  return <><section className="hero" onMouseMove={tilt}>
    <div><h1>SITE GUARD AI</h1><h2>Intelligent industrial safety system</h2><p>See the risk. Detect the danger. Protect every life.</p>
      <div className="row"><Link className="btn" to="/lab">Start live scan</Link><Link className="btn" to="/lab">Upload media</Link><Link className="btn" to="/live">View live cameras</Link><Link className="btn" to="/employees/register">Register employee</Link><Link className="btn" to="/employees">Manage employees</Link><Link className="btn" to="/alerts">View alerts</Link></div>
      <p role="status">{error || "System online"}</p>
      <dl>{[["Person detections", a?.people], ["Online cameras", a?.cameras], ["Open violations", open], ["Compliance", a?.compliance == null ? null : a.compliance + "%"]].map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v ?? "—"}</dd></div>)}</dl></div>
    <figure><img src="/images/dashboard-worker.jpg" alt="Holographic construction worker facing a digital building" /><HoloScene /></figure>
  </section>
  <section className="panel sg-emp-kpi-panel" aria-label="Employee Identification Statistics">
    <div className="sg-emp-kpi-grid">
      {[
        ["Total Registered Employees", a?.registered_employees, "cyan"],
        ["Total Identified Employees", a?.identified_employees, "cyan"],
        ["Total Unknown Persons", a?.unknown_persons, "warn"],
        ["Scan Reports", a?.total_person_detections, "cyan"],
        ["Compliant Employees", a?.compliant_employees, "ok"],
        ["Non-Compliant Employees", a?.non_compliant_employees, "bad"],
      ].map(([label, val, tone]) => (
        <div className={`sg-kpi-card sg-kpi-${tone}`} key={label}>
          <span className="sg-kpi-label">{label}</span>
          <strong className="sg-kpi-val">{val ?? "—"}</strong>
        </div>
      ))}
    </div>
  </section>
  <section className="panel"><h3>Recent incidents</h3>{inc?.slice(0, 5).map(i => <p key={i.id}>{i.time.replace("T", " ")}, {i.camera}: <b>{i.label}</b></p>)}{!inc?.length && <p>No incidents recorded yet.</p>}</section>
  <EmployeeSafetyScanReport /></>;
}
