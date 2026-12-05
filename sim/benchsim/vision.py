"""Classic CV for the cell (OpenCV): ArUco fixture localisation, metric top-down rectification,
grid crops for the VLM, pad/pin snapping.

Fixture frame: mm, origin = plate centre, x right, y back (toward instruments), z up from plate top.
Rectified image: orthographic view of the plane z = plane_z (default: PCB top), px_per_mm pixels per mm,
                 image x -> +x, image y -> -y (north up).
"""
from __future__ import annotations

import base64
import math
import time
import uuid

import cv2
import numpy as np

_STORE: dict[str, dict] = {}


def decode_image(data_url: str) -> np.ndarray:
    b64 = data_url.split(",", 1)[1] if "," in data_url else data_url
    arr = np.frombuffer(base64.b64decode(b64), np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("cannot decode image")
    return img


def encode_image(img: np.ndarray, fmt: str = ".jpg", quality: int = 90) -> str:
    params = [cv2.IMWRITE_JPEG_QUALITY, quality] if fmt == ".jpg" else []
    ok, buf = cv2.imencode(fmt, img, params)
    mime = "image/jpeg" if fmt == ".jpg" else "image/png"
    return f"data:{mime};base64," + base64.b64encode(buf.tobytes()).decode()


def aruco_dict():
    return cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)


def marker_png(marker_id: int, px: int = 400) -> bytes:
    img = cv2.aruco.generateImageMarker(aruco_dict(), marker_id, px)
    border = px // 6
    img = cv2.copyMakeBorder(img, border, border, border, border, cv2.BORDER_CONSTANT, value=255)
    return cv2.imencode(".png", img)[1].tobytes()


def detect_markers(img: np.ndarray):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # From kiara/main's table-tag detector: refine small marker corners at 2x,
    # then return original pixels so downstream intrinsics stay in the camera frame.
    scale = 2 if gray.shape[1] < 1000 else 1
    if scale > 1:
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    params = cv2.aruco.DetectorParameters()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    det = cv2.aruco.ArucoDetector(aruco_dict(), params)
    corners, ids, _ = det.detectMarkers(gray)
    out = {}
    if ids is not None:
        for c, i in zip(corners, ids.flatten()):
            out[int(i)] = c.reshape(4, 2) / scale
    return out


def marker_corners_mm(mk: dict) -> np.ndarray:
    """OpenCV corner order (TL, TR, BR, BL of the marker image) in the fixture frame, honouring the printed rotation."""
    cx, cy = mk["center"][0] * 1000, mk["center"][1] * 1000
    s = mk["size"] * 1000 / 2
    a = math.radians(mk.get("rot_deg", 0))
    ca, sa = math.cos(a), math.sin(a)
    out = []
    for x, y in [(-s, s), (s, s), (s, -s), (-s, -s)]:
        out.append([cx + ca * x - sa * y, cy + sa * x + ca * y, 0.0])
    return np.array(out)


def intrinsics(width: int, height: int, fovy_deg: float) -> np.ndarray:
    fy = (height / 2) / math.tan(math.radians(fovy_deg) / 2)
    return np.array([[fy, 0, width / 2], [0, fy, height / 2], [0, 0, 1]], dtype=np.float64)


def locate_fixture(img: np.ndarray, fixture: dict, fovy_deg: float | None, plane_z_mm: float,
                   px_per_mm: float = 8.0, K: np.ndarray | None = None, dist: np.ndarray | None = None) -> dict:
    """fixture: meta['fixture'] (markers with centers/size in metres)."""
    h, w = img.shape[:2]
    found = detect_markers(img)
    obj, imgp, used = [], [], []
    for mk in fixture["markers"]:
        if mk["id"] not in found or mk.get("inferred"):
            continue
        # OpenCV corner order: TL, TR, BR, BL of the marker image (rot_deg: how the sheet lies on the desk)
        obj += marker_corners_mm(mk).tolist()
        imgp += found[mk["id"]].tolist()
        used.append(mk["id"])
    if len(used) < 2:
        raise ValueError(f"need >= 2 fixture markers, found {sorted(found)}")
    obj = np.array(obj, np.float64)
    imgp = np.array(imgp, np.float64)
    if K is None:
        K = intrinsics(w, h, fovy_deg or 30.0)
    dist = np.zeros(5) if dist is None else dist
    ok, rvec, tvec = cv2.solvePnP(obj, imgp, K, dist, flags=cv2.SOLVEPNP_ITERATIVE)
    if not ok:
        raise ValueError("solvePnP failed")
    proj, _ = cv2.projectPoints(obj, rvec, tvec, K, dist)
    reproj = float(np.sqrt(np.mean(np.sum((proj.reshape(-1, 2) - imgp) ** 2, axis=1))))
    R, _ = cv2.Rodrigues(rvec)
    # homography plane(z=plane_z, mm) -> image
    Hp = K @ np.column_stack([R[:, 0], R[:, 1], R[:, 2] * plane_z_mm + tvec.flatten()])
    # rectified area: the whole plate, or `work_size` (m, centred) when the plate is a big base board
    ws = fixture.get("work_size") or fixture["size"]
    fw, fd = ws[0] * 1000, ws[1] * 1000
    x_min, y_max = -fw / 2, fd / 2
    out_w, out_h = int(round(fw * px_per_mm)), int(round(fd * px_per_mm))
    A = np.array([[1 / px_per_mm, 0, x_min], [0, -1 / px_per_mm, y_max], [0, 0, 1]])
    M = Hp @ A
    rect = cv2.warpPerspective(img, M, (out_w, out_h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                               borderMode=cv2.BORDER_CONSTANT, borderValue=(40, 40, 40))
    cam_pos = (-R.T @ tvec).flatten()
    board = detect_board(rect, px_per_mm, x_min, y_max, fixture, cam_pos, plane_z_mm)
    image_id = uuid.uuid4().hex[:10]
    _STORE[image_id] = {"img": rect, "ppm": px_per_mm, "x_min": x_min, "y_max": y_max, "t": time.time()}
    _gc()
    return {
        "image_id": image_id, "rectified": encode_image(rect), "px_per_mm": px_per_mm,
        "extent_mm": {"x_min": x_min, "x_max": -x_min, "y_min": -y_max, "y_max": y_max},
        "markers_used": used, "markers_seen": sorted(found), "reprojection_px": round(reproj, 3),
        "camera_pos_mm": cam_pos.round(1).tolist(), "board": board, "plane_z_mm": plane_z_mm,
    }


def detect_board(rect: np.ndarray, ppm: float, x_min: float, y_max: float, fixture: dict,
                 cam_pos: np.ndarray | None = None, plane_z_mm: float = 0.0) -> dict | None:
    """PCB outline on the (light) fixture plate: everything that differs strongly from the plate colour.

    `rect` is rectified at the board-top plane (plane_z_mm above the plate). Plate and markers lie lower, so they
    appear shifted toward the point under the camera (parallax): their outlines are projected with the camera
    position before masking. Matters for tall stacks (HAT on a Pi: 18 mm above the plate)."""
    h, w = rect.shape[:2]
    hsv = cv2.cvtColor(rect, cv2.COLOR_BGR2HSV)
    lab = cv2.cvtColor(rect, cv2.COLOR_BGR2LAB).astype(np.float32)
    k_par = 1.0
    c_xy = np.zeros(2)
    if cam_pos is not None and cam_pos[2] > plane_z_mm + 1:
        k_par = (cam_pos[2] - plane_z_mm) / cam_pos[2]
        c_xy = np.asarray(cam_pos[:2], float)

    def px(x_mm: float, y_mm: float) -> tuple[int, int]:      # plate-level point -> pixel in the rectified image
        x, y = c_xy + (np.array([x_mm, y_mm]) - c_xy) * k_par
        return int(round((x - x_min) * ppm)), int(round((y_max - y) * ppm))

    def box(cx: float, cy: float, hx: float, hy: float) -> tuple[int, int, int, int]:
        (u0, v1), (u1, v0) = px(cx - hx, cy - hy), px(cx + hx, cy + hy)
        return max(0, v0), min(h, v1), max(0, u0), min(w, u1)

    # the plate (minus a small rim) = where a board can be; markers (+ quiet zone) are not board
    plate_px = np.zeros((h, w), np.uint8)
    v0, v1, u0, u1 = box(0, 0, fixture["size"][0] * 500 - 3, fixture["size"][1] * 500 - 3)
    plate_px[v0:v1, u0:u1] = 1
    for mk in fixture["markers"]:
        v0, v1, u0, u1 = box(mk["center"][0] * 1000, mk["center"][1] * 1000, mk["size"] * 650, mk["size"] * 650)
        if v1 > v0 and u1 > u0:
            plate_px[v0:v1, u0:u1] = 0
    if plate_px.sum() < 100:
        return None
    plate = np.median(lab[plate_px > 0], axis=0)      # the board covers a small part of the plate
    diff = np.linalg.norm(lab - plate, axis=2)
    mask = (((diff > 28) | (hsv[..., 2] < 90)) & (plate_px > 0)).astype(np.uint8) * 255
    k = max(3, int(ppm * 2))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return None
    c = max(cnts, key=cv2.contourArea)
    if cv2.contourArea(c) < (15 * ppm) ** 2:
        return None
    (u, v), (bw, bh), ang = cv2.minAreaRect(c)
    if bw < bh:
        bw, bh, ang = bh, bw, ang + 90
    ang = -ang  # image y is flipped relative to fixture y
    while ang > 45:
        ang -= 90
        bw, bh = bh, bw
    while ang < -45:
        ang += 90
        bw, bh = bh, bw
    return {"cx_mm": round(x_min + u / ppm, 2), "cy_mm": round(y_max - v / ppm, 2), "w_mm": round(bw / ppm, 2),
            "h_mm": round(bh / ppm, 2), "yaw_deg": round(float(ang), 2)}


def _gc():
    if len(_STORE) > 30:
        for k in sorted(_STORE, key=lambda k: _STORE[k]["t"])[:-30]:
            _STORE.pop(k, None)


def _get(image_id: str) -> dict:
    if image_id not in _STORE:
        raise KeyError(f"unknown image_id {image_id} (call locate_pcb first)")
    return _STORE[image_id]


def mm_to_px(s: dict, x: float, y: float) -> tuple[float, float]:
    return (x - s["x_min"]) * s["ppm"], (s["y_max"] - y) * s["ppm"]


def crop_with_grid(image_id: str, center_mm: tuple[float, float], size_mm: float, out_px: int = 900,
                   grid_mm: float = 5.0, marks: list[dict] | None = None) -> dict:
    """Square crop around center (fixture mm), upscaled, with a labelled mm grid (fixture coordinates)."""
    s = _get(image_id)
    img = s["img"]
    cx, cy = center_mm
    half = size_mm / 2
    x0, x1, y0, y1 = cx - half, cx + half, cy - half, cy + half
    scale = out_px / size_mm
    # affine: out px -> src px
    A = np.array([[1 / scale * s["ppm"], 0, (x0 - s["x_min"]) * s["ppm"]],
                  [0, 1 / scale * s["ppm"], (s["y_max"] - y1) * s["ppm"]]], dtype=np.float64)
    out = cv2.warpAffine(img, A, (out_px, out_px), flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
                         borderMode=cv2.BORDER_CONSTANT, borderValue=(30, 30, 30))
    overlay = out.copy()
    g0x = math.ceil(x0 / grid_mm) * grid_mm
    g0y = math.ceil(y0 / grid_mm) * grid_mm
    font = cv2.FONT_HERSHEY_SIMPLEX
    fs = max(0.35, out_px / 2200)
    xs = np.arange(g0x, x1 + 1e-6, grid_mm)
    ys = np.arange(g0y, y1 + 1e-6, grid_mm)
    for gx in xs:
        u = int(round((gx - x0) * scale))
        major = abs(gx / (grid_mm * 2) - round(gx / (grid_mm * 2))) < 1e-6
        cv2.line(overlay, (u, 0), (u, out_px), (0, 230, 255) if major else (0, 180, 210), 1, cv2.LINE_AA)
    for gy in ys:
        v = int(round((y1 - gy) * scale))
        major = abs(gy / (grid_mm * 2) - round(gy / (grid_mm * 2))) < 1e-6
        cv2.line(overlay, (0, v), (out_px, v), (0, 230, 255) if major else (0, 180, 210), 1, cv2.LINE_AA)
    out = cv2.addWeighted(overlay, 0.55, out, 0.45, 0)
    for gx in xs:
        u = int(round((gx - x0) * scale))
        _label(out, f"{gx:g}", (u + 2, 14), fs, font)
    for gy in ys:
        v = int(round((y1 - gy) * scale))
        _label(out, f"{gy:g}", (2, v - 3), fs, font)
    for mk in marks or []:
        u = int(round((mk["x"] - x0) * scale))
        v = int(round((y1 - mk["y"]) * scale))
        cv2.drawMarker(out, (u, v), (255, 0, 255), cv2.MARKER_CROSS, 24, 2)
    return {"image": encode_image(out, ".jpg", 92), "x0": x0, "y0": y0, "x1": x1, "y1": y1, "px_per_mm": scale,
            "grid_mm": grid_mm}


def _label(img, text, org, fs, font):
    cv2.putText(img, text, org, font, fs, (0, 0, 0), 3, cv2.LINE_AA)
    cv2.putText(img, text, org, font, fs, (255, 255, 255), 1, cv2.LINE_AA)


def snap_to_feature(image_id: str, x_mm: float, y_mm: float, radius_mm: float = 2.0) -> dict:
    """Refine a coarse location to the nearest pad / pin / hole centre (bright metal or dark hole blobs)."""
    s = _get(image_id)
    img, ppm = s["img"], s["ppm"]
    u, v = mm_to_px(s, x_mm, y_mm)
    r = int(radius_mm * ppm * 2)
    x0, y0 = max(0, int(u - r)), max(0, int(v - r))
    roi = img[y0:int(v + r), x0:int(u + r)]
    if roi.size == 0:
        return {"x_mm": x_mm, "y_mm": y_mm, "snapped": False, "reason": "outside image"}
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    cands = []
    # bright metallic (gold / silver / tin) blobs
    metal = ((hsv[..., 2] > 150) & ((hsv[..., 1] < 90) | ((hsv[..., 0] > 12) & (hsv[..., 0] < 35)))).astype(np.uint8)
    dark = (gray < max(30, np.percentile(gray, 8))).astype(np.uint8)
    for kind, mask in (("metal", metal), ("hole", dark)):
        n, lab, stats, cents = cv2.connectedComponentsWithStats(mask)
        for i in range(1, n):
            area_mm2 = stats[i, cv2.CC_STAT_AREA] / ppm ** 2
            if 0.15 < area_mm2 < 6.0:
                cu, cv_ = cents[i]
                d = math.hypot(cu + x0 - u, cv_ + y0 - v) / ppm
                if d <= radius_mm:
                    cands.append((d + (0.15 if kind == "hole" else 0), kind, cu + x0, cv_ + y0, area_mm2))
    if not cands:
        return {"x_mm": x_mm, "y_mm": y_mm, "snapped": False, "reason": "no pad-like feature nearby"}
    d, kind, cu, cv_, area = min(cands)
    return {"x_mm": round(s["x_min"] + cu / ppm, 2), "y_mm": round(s["y_max"] - cv_ / ppm, 2), "snapped": True,
            "kind": kind, "shift_mm": round(d, 2), "area_mm2": round(area, 2)}


def rectify_with_pose(img: np.ndarray, fovy_deg: float, cam_pos_fx_mm: np.ndarray, R_cam_fx: np.ndarray,
                      plane_z_mm: float, center_mm: tuple[float, float], size_mm: float, px_per_mm: float = 20.0) -> dict:
    """Ortho view of a square region of the plane z=plane_z (fixture frame) from a camera with KNOWN pose
    (gripper cam: pose from the twin's FK). R_cam_fx: columns = camera x(right), y(down), z(forward) in fixture frame.
    """
    h, w = img.shape[:2]
    K = intrinsics(w, h, fovy_deg)
    R = R_cam_fx.T                          # fixture -> camera
    t = -R @ cam_pos_fx_mm
    Hp = K @ np.column_stack([R[:, 0], R[:, 1], R[:, 2] * plane_z_mm + t])
    half = size_mm / 2
    x_min, y_max = center_mm[0] - half, center_mm[1] + half
    n = int(round(size_mm * px_per_mm))
    A = np.array([[1 / px_per_mm, 0, x_min], [0, -1 / px_per_mm, y_max], [0, 0, 1]])
    rect = cv2.warpPerspective(img, Hp @ A, (n, n), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                               borderMode=cv2.BORDER_CONSTANT, borderValue=(30, 30, 30))
    image_id = uuid.uuid4().hex[:10]
    _STORE[image_id] = {"img": rect, "ppm": px_per_mm, "x_min": x_min, "y_max": y_max, "t": time.time()}
    _gc()
    return {"image_id": image_id, "rectified": encode_image(rect), "px_per_mm": px_per_mm,
            "extent_mm": {"x_min": x_min, "x_max": x_min + size_mm, "y_min": y_max - size_mm, "y_max": y_max}}
