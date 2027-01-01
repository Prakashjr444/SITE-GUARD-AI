import { useEffect, useState } from "react";
import { api } from "../services/api";
export default function useApi(path, every = 5000) {
  const [data, set] = useState(null), [error, setError] = useState("");
  const load = () => api(path).then(d => { set(d); setError(""); }).catch(() => setError("Backend unreachable. Start it on port 8000."));
  useEffect(() => { load(); const t = setInterval(load, every); return () => clearInterval(t); }, [path]);
  return { data, error, load };
}
