# SITE GUARD AI
Needs Python 3.11 and Node 18+. Open this folder in VS Code.

## Terminal 1: backend
    python -m venv .venv
    .venv\Scripts\activate          (macOS/Linux: source .venv/bin/activate)
    pip install -r requirements.txt
    cd backend
    uvicorn main:app --port 8000

The first run downloads yolov8n.pt (internet needed).

## Terminal 2: frontend
    cd frontend
    npm install
    npm run dev
Open http://localhost:5173 (use this exact address).

## Model weights
yolov8n detects people and vehicles only. Put YOLO-format trained weights in `backend/weights/ppe.pt`
(classes such as helmet, no-helmet, vest, no-vest, gloves, boots) and optionally `fire.pt` (fire, smoke),
then restart. Violation class names must start with "no-", "no_" or "no ". Only load weights you trust.
Accuracy depends on the training data.

### Face matching models (separate from YOLOv8)
Employee identification uses OpenCV Zoo ONNX models stored in `backend/weights/` (NOT YOLOv8):
- `face_detection_yunet_2023mar.onnx` (YuNet face detector + landmark alignment)
- `face_recognition_sface_2021dec.onnx` (SFace facial embedding extractor & cosine matcher)

If you need to re-download them:
    python -c "import urllib.request, pathlib; w=pathlib.Path('backend/weights'); w.mkdir(parents=True, exist_ok=True); urllib.request.urlretrieve('https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx', str(w/'face_detection_yunet_2023mar.onnx')); urllib.request.urlretrieve('https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx', str(w/'face_recognition_sface_2021dec.onnx'))"

Biometric templates are encrypted at rest with Fernet (`cryptography`). The key is loaded from
`SITEGUARD_BIOMETRIC_KEY` if set, otherwise auto-generated at `backend/.secrets/biometric.key` (gitignored).
Administrator access to Employee Registration, Employee Management, protected photos, and consent withdrawal
is protected by a PBKDF2-hashed admin password configured on first visit to `/employees` or `/employees/register`
(or via `SITEGUARD_ADMIN_PASSWORD`).

## Test media
Use your own JPG, PNG or MP4 files containing people.

## Implemented
Six pages, image/video/webcam detection, zone intrusion (drag on the viewport), alerts with cooldown,
evidence images, incident history, analytics, CSV, browser print to PDF, camera registry.

## Not implemented
Fall detection, machinery proximity, face blurring, AI assistant, model selector, heatmap, upload/video
progress bar, live IP-camera viewing (connection test only), GLB 3D models, Tailwind/GSAP/Framer Motion/Drei.
Zones are drawn per viewer session; the camera registry zone field is a note and is not applied automatically.
Video output uses the mp4v codec: if the browser will not play it, download and open in VLC.
This is a local prototype with no login. Do not expose it to a network, and do not rely on it as the only safety control.
