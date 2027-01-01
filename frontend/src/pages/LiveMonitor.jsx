import { useEffect, useState } from "react";
import Detector from "../components/Detector";
export default function LiveMonitor() {
  const [n, setN] = useState(1), [time, setTime] = useState(new Date());
  useEffect(() => { const t = setInterval(() => setTime(new Date()), 1000); return () => clearInterval(t); }, []);
  return <><h1>Live surveillance</h1><div className="row">{[1, 2, 3].map(k => <button key={k} onClick={() => setN(k)}>{k}×{k} view</button>)}<span>{time.toLocaleString()}</span></div>
    <div className="grid" style={{ "--n": n }}>{Array.from({ length: n * n }, (_, i) => <div key={i}><h3>CAM {i + 1}</h3><Detector camera={`CAM ${i + 1}`} upload={false} /></div>)}</div></>;
}
