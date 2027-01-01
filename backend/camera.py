import cv2
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from database import q
from alerts import now

router = APIRouter(prefix="/cameras", tags=["Cameras"])


class Camera(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    location: str = ""
    kind: str = "webcam"
    url: str = ""
    zone: str = ""


def get_camera(camera_id):
    result = q(
        "SELECT * FROM cameras WHERE id=?",
        (camera_id,)
    )

    if not result:
        raise HTTPException(404, "Camera not found")

    return result[0]


@router.get("")
def all_cameras():

    cameras = q("SELECT * FROM cameras ORDER BY id DESC")

    return [
        {
            **c,
            "url": "configured" if c["url"] else ""
        }
        for c in cameras
    ]


@router.post("")
def add(c: Camera):

    name = c.name.strip()

    if not name:
        raise HTTPException(400, "Camera name is required")

    duplicate = q(
        "SELECT id FROM cameras WHERE LOWER(TRIM(name))=?",
        (name.lower(),)
    )

    if duplicate:
        raise HTTPException(
            409,
            "Camera with this name already exists"
        )

    result = q(
        """
        INSERT INTO cameras
        (name, location, kind, url, zone)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            name,
            c.location.strip(),
            c.kind,
            c.url,
            c.zone.strip()
        )
    )

    return {
        "success": True,
        "id": result,
        "message": "Camera registered successfully"
    }


@router.put("/{i}")
def edit(i: int, c: Camera):

    get_camera(i)

    duplicate = q(
        """
        SELECT id FROM cameras
        WHERE LOWER(TRIM(name))=? AND id != ?
        """,
        (c.name.strip().lower(), i)
    )

    if duplicate:
        raise HTTPException(
            409,
            "Another camera already uses this name"
        )

    q(
        """
        UPDATE cameras
        SET name=?, location=?, kind=?, url=?, zone=?
        WHERE id=?
        """,
        (
            c.name.strip(),
            c.location.strip(),
            c.kind,
            c.url,
            c.zone.strip(),
            i
        )
    )

    return {
        "success": True,
        "message": "Camera updated successfully"
    }


@router.delete("/{i}")
def remove(i: int):

    get_camera(i)

    q("DELETE FROM cameras WHERE id=?", (i,))

    return {
        "success": True,
        "message": "Camera removed successfully"
    }


@router.post("/{i}/test")
def test(i: int, browser_ok: bool = False):

    camera = get_camera(i)

    ok = False

    if camera["kind"] == "ip":

        if not camera["url"]:
            raise HTTPException(
                400,
                "IP camera stream URL is missing"
            )

        cap = cv2.VideoCapture(camera["url"])

        try:
            ok, frame = cap.read()

            if ok and frame is not None:
                ok = True
            else:
                ok = False

        finally:
            cap.release()

    else:

        ok = browser_ok

    q(
        """
        UPDATE cameras
        SET status=?, last_active=?
        WHERE id=?
        """,
        (
            "online" if ok else "offline",
            now() if ok else None,
            i
        )
    )

    return {
        "success": True,
        "online": bool(ok),
        "status": "online" if ok else "offline",
        "message": (
            "Camera connection successful"
            if ok
            else "Camera connection failed"
        )
    }