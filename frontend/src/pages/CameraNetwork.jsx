import { useState, useRef, useEffect } from "react";
import useApi from "../hooks/useApi";
import { api, json } from "../services/api";

const blank = {
  name: "",
  location: "",
  kind: "webcam",
  url: "",
  zone: ""
};

export default function CameraNetwork() {
  const { data, error, load } = useApi("/cameras");

  const [f, setF] = useState(blank);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(null);
  const [previewStream, setPreviewStream] = useState(null);
  const [previewCamera, setPreviewCamera] = useState(null);

  const videoRef = useRef(null);

  useEffect(() => {
    if (videoRef.current && previewStream) {
      videoRef.current.srcObject = previewStream;
      videoRef.current.play().catch(console.error);
    }
  }, [previewStream]);

  useEffect(() => {
    return () => {
      if (previewStream) {
        previewStream.getTracks().forEach(track => track.stop());
      }
    };
  }, [previewStream]);

  function update(key, value) {
    setF(prev => ({ ...prev, [key]: value }));
  }

  function stopPreview() {
    if (previewStream) {
      previewStream.getTracks().forEach(track => track.stop());
    }

    setPreviewStream(null);
    setPreviewCamera(null);
    setMsg("Camera preview stopped.");
  }

  async function save(e) {
    e.preventDefault();
    setMsg("");

    try {
      const name = f.name.trim();

      if (!name) {
        setMsg("Camera name is required.");
        return;
      }

      const duplicate = data?.some(
        c =>
          c.name.trim().toLowerCase() === name.toLowerCase()
          && c.id !== f.id
      );

      if (duplicate) {
        setMsg("Camera name already exists!");
        return;
      }

      const editing = Boolean(f.id);

      await api(
        "/cameras" + (editing ? "/" + f.id : ""),
        json(editing ? "PUT" : "POST", {
          ...f,
          name
        })
      );

      setF(blank);
      setMsg(editing
        ? "Camera updated successfully!"
        : "Camera registered successfully!"
      );

      await load();

    } catch (e) {
      setMsg(e.message);
    }
  }

  async function test(c) {
    setBusy(c.id);
    setMsg("");

    try {
      if (c.kind !== "ip") {
        // Open actual webcam and keep it running
        const stream = await navigator.mediaDevices.getUserMedia({
          video: true,
          audio: false
        });

        if (previewStream) {
          previewStream.getTracks().forEach(track => track.stop());
        }

        setPreviewStream(stream);
        setPreviewCamera(c);

        const result = await api(
          `/cameras/${c.id}/test?browser_ok=true`,
          { method: "POST" }
        );

        setMsg(result.message || "Camera connected successfully!");
      } else {
        const result = await api(
          `/cameras/${c.id}/test`,
          { method: "POST" }
        );

        setMsg(
          result.message ||
          (result.online
            ? "IP camera connected!"
            : "IP camera connection failed.")
        );
      }

      await load();

    } catch (e) {
      setMsg("Camera connection failed: " + e.message);
    } finally {
      setBusy(null);
    }
  }

  function editCamera(c) {
    setF({
      ...c,
      url: ""
    });

    setMsg("Editing camera: " + c.name);

    window.scrollTo({
      top: 0,
      behavior: "smooth"
    });
  }

  async function removeCamera(c) {
    if (!window.confirm(`Remove camera "${c.name}"?`)) return;

    try {
      await api(
        "/cameras/" + c.id,
        { method: "DELETE" }
      );

      if (previewCamera?.id === c.id) {
        stopPreview();
      }

      if (f.id === c.id) {
        setF(blank);
      }

      setMsg("Camera removed successfully!");
      await load();

    } catch (e) {
      setMsg(e.message);
    }
  }

  return (
    <>
      <h1>Smart Camera Network</h1>

      <div className="cube" aria-hidden="true">
        <i />
      </div>

      <p role="status">
        {error || msg}
      </p>

      <form className="panel row" onSubmit={save}>
        <input
          required
          placeholder="Camera name"
          value={f.name}
          onChange={e => update("name", e.target.value)}
        />

        <input
          placeholder="Location"
          value={f.location}
          onChange={e => update("location", e.target.value)}
        />

        <input
          placeholder="Zone"
          value={f.zone}
          onChange={e => update("zone", e.target.value)}
        />

        <select
          value={f.kind}
          onChange={e => update("kind", e.target.value)}
        >
          <option value="webcam">Webcam / USB / Mobile browser</option>
          <option value="ip">IP Camera</option>
        </select>

        {f.kind === "ip" && (
          <input
            placeholder="RTSP / Camera Stream URL"
            value={f.url}
            onChange={e => update("url", e.target.value)}
          />
        )}

        <button type="submit">
          {f.id ? "Save Changes" : "Register Camera"}
        </button>

        {f.id && (
          <button
            type="button"
            onClick={() => setF(blank)}
          >
            Cancel Edit
          </button>
        )}
      </form>

      {previewStream && (
        <div className="panel">
          <h2>Live Camera Preview</h2>

          <p>
            🟢 {previewCamera?.name} — CAMERA RUNNING
          </p>

          <video
            ref={videoRef}
            autoPlay
            muted
            playsInline
            style={{
              width: "100%",
              maxWidth: "800px",
              borderRadius: "12px",
              background: "#000"
            }}
          />

          <br />

          <button onClick={stopPreview}>
            Stop Camera
          </button>
        </div>
      )}

      <h2>Registered Cameras</h2>

      {data?.map(c => (
        <div className="panel row" key={c.id}>
          <b>{c.name}</b>

          <span>{c.location}</span>
          <span>{c.zone}</span>

          <span>
            Status:
            <b>
              {c.status === "online"
                ? " 🟢 ONLINE"
                : " 🔴 OFFLINE"}
            </b>
          </span>

          <span>
            Last active: {c.last_active || "Never"}
          </span>

          <button
            disabled={busy === c.id}
            onClick={() => test(c)}
          >
            {busy === c.id ? "Connecting..." : "Test / Reconnect"}
          </button>

          <button onClick={() => editCamera(c)}>
            Edit
          </button>

          <button onClick={() => removeCamera(c)}>
            Remove
          </button>
        </div>
      ))}

      {data && data.length === 0 && (
        <p>No cameras registered yet.</p>
      )}
    </>
  );
}