"""Deterministic synthetic PoseData sequences, temp MP4 writers & real media locators."""

from __future__ import annotations

import os
from typing import List, Optional, Tuple

import cv2
import numpy as np

from tests_e2e.isolation import ASD_ROOT


def make_pose(
    timestamp: float,
    *,
    posture: str = "upright",
    cx: float = 0.5,
    cy: float = 0.45,
    scale: float = 0.65,
    angle: Optional[float] = None,
    height_ratio: Optional[float] = None,
    bbox_aspect: Optional[float] = None,
    wrists_above_nose: bool = False,
    jitter: float = 0.0,
    is_detected: bool = True,
    confidence: float = 0.95,
    frame_aspect: float = 640.0 / 480.0,
):
    """Build a deterministic PoseData instance with consistent landmarks & derived metrics."""
    from models import PoseData

    if not is_detected:
        return PoseData(is_detected=False, timestamp=timestamp, posture="unknown", frame_aspect=frame_aspect)

    if posture == "upright":
        nose = (cx, max(0.05, cy - 0.30 * scale) + jitter)
        l_sh = (cx - 0.06, max(0.08, cy - 0.18 * scale) + jitter)
        r_sh = (cx + 0.06, max(0.08, cy - 0.18 * scale) + jitter)
        l_hip = (cx - 0.05, cy + 0.05 * scale + jitter)
        r_hip = (cx + 0.05, cy + 0.05 * scale + jitter)
        l_knee = (cx - 0.05, min(0.92, cy + 0.24 * scale) + jitter)
        r_knee = (cx + 0.05, min(0.92, cy + 0.24 * scale) + jitter)
        l_ank = (cx - 0.05, min(0.97, cy + 0.42 * scale) + jitter)
        r_ank = (cx + 0.05, min(0.97, cy + 0.42 * scale) + jitter)
        l_elb = (cx - 0.09, l_sh[1] + 0.10 * scale)
        r_elb = (cx + 0.09, r_sh[1] + 0.10 * scale)
        l_wri = (cx - 0.08, nose[1] - 0.08 if wrists_above_nose else l_sh[1] + 0.20 * scale)
        r_wri = (cx + 0.08, nose[1] - 0.08 if wrists_above_nose else r_sh[1] + 0.20 * scale)
        body_angle = 88.0 if angle is None else angle
        h_ratio = 0.92 if height_ratio is None else height_ratio
        b_aspect = 0.32 if bbox_aspect is None else bbox_aspect
    elif posture == "sitting":
        nose = (cx, cy - 0.20 * scale + jitter)
        l_sh = (cx - 0.06, cy - 0.10 * scale + jitter)
        r_sh = (cx + 0.06, cy - 0.10 * scale + jitter)
        l_hip = (cx - 0.05, cy + 0.08 * scale + jitter)
        r_hip = (cx + 0.05, cy + 0.08 * scale + jitter)
        l_knee = (cx - 0.06, cy + 0.16 * scale + jitter)
        r_knee = (cx + 0.06, cy + 0.16 * scale + jitter)
        l_ank = (cx - 0.06, cy + 0.30 * scale + jitter)
        r_ank = (cx + 0.06, cy + 0.30 * scale + jitter)
        l_elb = (cx - 0.09, l_sh[1] + 0.08 * scale)
        r_elb = (cx + 0.09, r_sh[1] + 0.08 * scale)
        l_wri = (cx - 0.08, nose[1] - 0.07 if wrists_above_nose else l_hip[1])
        r_wri = (cx + 0.08, nose[1] - 0.07 if wrists_above_nose else r_hip[1])
        body_angle = 75.0 if angle is None else angle
        h_ratio = 0.68 if height_ratio is None else height_ratio
        b_aspect = 0.55 if bbox_aspect is None else bbox_aspect
    else:  # lying
        nose = (max(0.05, cx - 0.25 * scale) + jitter, cy - 0.02 + jitter)
        l_sh = (cx - 0.14 * scale + jitter, cy - 0.01 + jitter)
        r_sh = (cx - 0.14 * scale + jitter, cy + 0.01 + jitter)
        l_hip = (cx + 0.04 * scale + jitter, cy - 0.01 + jitter)
        r_hip = (cx + 0.04 * scale + jitter, cy + 0.01 + jitter)
        l_knee = (cx + 0.18 * scale + jitter, cy + 0.01 + jitter)
        r_knee = (cx + 0.18 * scale + jitter, cy + 0.02 + jitter)
        l_ank = (min(0.95, cx + 0.30 * scale) + jitter, cy + 0.01 + jitter)
        r_ank = (min(0.95, cx + 0.30 * scale) + jitter, cy + 0.02 + jitter)
        l_elb = (cx - 0.06 * scale, cy + 0.03)
        r_elb = (cx - 0.06 * scale, cy - 0.03)
        l_wri = (cx + 0.02 * scale, cy + 0.04)
        r_wri = (cx + 0.02 * scale, cy - 0.04)
        body_angle = 12.0 if angle is None else angle
        h_ratio = 0.20 if height_ratio is None else height_ratio
        b_aspect = 2.40 if bbox_aspect is None else bbox_aspect

    torso_c = (
        (l_sh[0] + r_sh[0] + l_hip[0] + r_hip[0]) / 4.0,
        (l_sh[1] + r_sh[1] + l_hip[1] + r_hip[1]) / 4.0,
    )
    all_pts = [nose, l_sh, r_sh, l_hip, r_hip, l_knee, r_knee, l_ank, r_ank]
    ys = [p[1] for p in all_pts]
    body_h = max(ys) - min(ys)

    names = [
        "nose",
        "left_eye",
        "right_eye",
        "left_shoulder",
        "right_shoulder",
        "left_elbow",
        "right_elbow",
        "left_wrist",
        "right_wrist",
        "left_hip",
        "right_hip",
        "left_knee",
        "right_knee",
        "left_ankle",
        "right_ankle",
    ]
    vis = {n: 0.95 for n in names}

    return PoseData(
        nose=nose,
        left_eye=(nose[0] - 0.01, nose[1] - 0.01),
        right_eye=(nose[0] + 0.01, nose[1] - 0.01),
        left_shoulder=l_sh,
        right_shoulder=r_sh,
        left_elbow=l_elb,
        right_elbow=r_elb,
        left_wrist=l_wri,
        right_wrist=r_wri,
        left_hip=l_hip,
        right_hip=r_hip,
        left_knee=l_knee,
        right_knee=r_knee,
        left_ankle=l_ank,
        right_ankle=r_ank,
        torso_center=torso_c,
        body_height=body_h,
        body_angle=body_angle,
        bbox_aspect=b_aspect,
        body_length=scale,
        height_ratio=h_ratio,
        posture=posture,
        visibility=vis,
        is_detected=True,
        detection_confidence=confidence,
        timestamp=timestamp,
        frame_aspect=frame_aspect,
    )


def build_fall_sequence(
    start_ts: float = 1000.0,
    *,
    cx: float = 0.5,
    floor_y: float = 0.80,
    on_floor_seconds: float = 3.5,
) -> list:
    """Build deterministic upright -> rapid drop -> lying sequence triggering FallDetector."""
    seq = []
    # 0.0s .. 0.4s: standing upright
    for i in range(5):
        seq.append(make_pose(start_ts + i * 0.1, posture="upright", cx=cx, cy=0.40))
    # 0.5s .. 0.8s: rapid downward drop (> 1.2 L/s)
    drop_steps = [
        (0.5, 0.50, 52.0, 0.72, 0.8),
        (0.6, 0.62, 38.0, 0.50, 1.1),
        (0.7, 0.74, 20.0, 0.30, 1.8),
        (0.8, floor_y, 12.0, 0.20, 2.4),
    ]
    for dt, cy, ang, hr, asp in drop_steps:
        seq.append(
            make_pose(
                start_ts + dt,
                posture="lying" if ang < 45.0 else "sitting",
                cx=cx,
                cy=cy,
                angle=ang,
                height_ratio=hr,
                bbox_aspect=asp,
            )
        )
    # 0.9s .. 0.9 + on_floor_seconds: lying immobile on floor
    steps = int(on_floor_seconds / 0.25) + 1
    for i in range(1, steps + 1):
        seq.append(make_pose(start_ts + 0.8 + i * 0.25, posture="lying", cx=cx, cy=floor_y))
    return seq


def build_immobility_sequence(
    start_ts: float = 2000.0,
    *,
    cx: float = 0.5,
    cy: float = 0.80,
    duration: float = 16.0,
    step: float = 0.5,
) -> list:
    """Build deterministic lying immobile sequence spanning 0..duration seconds."""
    count = int(duration / step) + 1
    return [make_pose(start_ts + i * step, posture="lying", cx=cx, cy=cy) for i in range(count)]


def write_synthetic_mp4(
    path: str,
    *,
    num_frames: int = 24,
    width: int = 640,
    height: int = 480,
    fps: float = 15.0,
) -> str:
    """Write a non-blank, moving synthetic MP4 video file using OpenCV."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height))
    if not writer.isOpened():
        raise RuntimeError(f"Unable to open cv2.VideoWriter for {path}")
    try:
        for idx in range(num_frames):
            frame = np.full((height, width, 3), 36, dtype=np.uint8)
            x = int(60 + (idx * 14) % (width - 140))
            y = int(height // 2 + 40 * np.sin(idx * 0.3))
            cv2.rectangle(frame, (x, y - 40), (x + 80, y + 40), (40, 200, 240), -1)
            cv2.putText(frame, f"F{idx}", (24, 48), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
            writer.write(frame)
    finally:
        writer.release()
    return path


def get_detectable_sample_clip() -> str:
    return os.path.join(ASD_ROOT, "static", "records", "incident_1791804958.mp4")


def get_detectable_images() -> Tuple[str, str]:
    return (
        os.path.join(ASD_ROOT, "report", "images", "demo_fall.jpg"),
        os.path.join(ASD_ROOT, "report", "images", "demo_immobility.jpg"),
    )
