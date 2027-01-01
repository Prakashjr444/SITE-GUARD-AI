import './spark.js';
import { createRoot } from "react-dom/client";
import { lazy, Suspense } from "react";
import { BrowserRouter, Routes, Route, NavLink, useLocation } from "react-router-dom";
import "./styles/app.css";
const P = [
  ["/", "Dashboard", "", () => import("./pages/Dashboard")],
  ["/lab", "Detection lab", "circuit", () => import("./pages/DetectionLab")],
  ["/live", "Live monitor", "tunnel", () => import("./pages/LiveMonitor")],
  ["/cameras", "Cameras", "cctv", () => import("./pages/CameraNetwork")],
  ["/employees", "Employees", "circuit", () => import("./pages/EmployeeManagement")],
  ["/employees/register", "Register", "cctv", () => import("./pages/EmployeeRegistration")],
  ["/analytics", "Analytics", "circuit", () => import("./pages/Analytics")],
  ["/alerts", "Alerts", "tunnel", () => import("./pages/Alerts")],
].map(([path, name, bg, load]) => ({ path, name, bg, Page: lazy(load) }));
function App() {
  const { pathname } = useLocation(), cur = P.find(p => p.path === pathname) || P[0];
  return <><div className="bg" style={cur.bg ? { backgroundImage: `linear-gradient(#02050dbb,#02050de6),url(/images/${cur.bg}-background.jpg)` } : {}} />
    <nav>{P.map(p => <NavLink key={p.path} to={p.path}>{p.name}</NavLink>)}</nav>
    <main key={pathname}><Suspense fallback={<p>Loading…</p>}><Routes>{P.map(({ path, Page }) => <Route key={path} path={path} element={<Page />} />)}</Routes></Suspense></main></>;
}
createRoot(document.getElementById("root")).render(<BrowserRouter><App /></BrowserRouter>);

