export const API = import.meta.env.VITE_API || "http://localhost:8000";
export async function api(path, opts = {}) {
  const r = await fetch(API + path, { credentials: "include", ...opts });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
}
export const json = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
export const settings = () => ({ conf: 0.4, sound: true, voice: true, cooldown: 15, ...JSON.parse(localStorage.getItem("sg") || "{}") });
