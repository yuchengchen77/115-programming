"""使用 Streamlit 與 MediaPipe Tasks 偵測圖片中的人體骨架。"""

from __future__ import annotations

import shutil
import tempfile
import urllib.request
from pathlib import Path
from urllib.error import URLError

import numpy as np
import streamlit as st
from PIL import Image, ImageDraw, UnidentifiedImageError


MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_lite/float16/1/pose_landmarker_lite.task"
)
MODEL_PATH = Path(__file__).resolve().parent / ".cache" / "pose_landmarker_lite.task"

# MediaPipe Pose Landmarker 的 33 個地標連線。
POSE_CONNECTIONS = (
    (0, 1), (1, 2), (2, 3), (3, 7), (0, 4), (4, 5), (5, 6), (6, 8), (9, 10),
    (11, 12), (11, 13), (13, 15), (15, 17), (15, 19), (15, 21), (17, 19),
    (12, 14), (14, 16), (16, 18), (16, 20), (16, 22), (18, 20),
    (11, 23), (12, 24), (23, 24),
    (23, 25), (25, 27), (27, 29), (29, 31), (27, 31),
    (24, 26), (26, 28), (28, 30), (30, 32), (28, 32),
)


def ensure_model_file() -> Path:
    """首次執行時下載 Pose Landmarker 模型，之後重複使用快取檔案。"""
    if MODEL_PATH.is_file() and MODEL_PATH.stat().st_size > 0:
        return MODEL_PATH

    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with urllib.request.urlopen(MODEL_URL, timeout=60) as response:
            with tempfile.NamedTemporaryFile(
                mode="wb", dir=MODEL_PATH.parent, suffix=".download", delete=False
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                shutil.copyfileobj(response, temporary_file)

        temporary_path.replace(MODEL_PATH)
        return MODEL_PATH
    except (OSError, URLError) as error:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise RuntimeError(
            "無法下載人體骨架偵測模型。請確認網路連線後重新執行。"
        ) from error


@st.cache_resource(show_spinner=False)
def get_pose_landmarker(model_path: str):
    """建立並快取新版 MediaPipe Tasks Pose Landmarker。"""
    try:
        from mediapipe.tasks import python
        from mediapipe.tasks.python import vision
    except ImportError as error:
        raise RuntimeError(
            "找不到 MediaPipe Tasks，請在目前的 Python 環境安裝 mediapipe。"
        ) from error

    options = vision.PoseLandmarkerOptions(
        base_options=python.BaseOptions(model_asset_path=model_path),
        running_mode=vision.RunningMode.IMAGE,
        num_poses=1,
        min_pose_detection_confidence=0.5,
        min_pose_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    return vision.PoseLandmarker.create_from_options(options)


def draw_pose(image: Image.Image, landmarks) -> Image.Image:
    """將偵測到的地標與骨架連線繪製到圖片上。"""
    result = image.copy()
    draw = ImageDraw.Draw(result)
    width, height = result.size
    line_width = max(2, min(width, height) // 300)
    joint_radius = max(3, line_width + 1)
    points = [
        (round(landmark.x * (width - 1)), round(landmark.y * (height - 1)))
        for landmark in landmarks
    ]

    def is_visible(index: int) -> bool:
        visibility = getattr(landmarks[index], "visibility", None)
        return visibility is None or visibility >= 0.5

    for start, end in POSE_CONNECTIONS:
        if is_visible(start) and is_visible(end):
            draw.line(
                (points[start], points[end]),
                fill=(0, 245, 160),
                width=line_width,
            )

    for index, (x, y) in enumerate(points):
        if is_visible(index):
            draw.ellipse(
                (
                    x - joint_radius,
                    y - joint_radius,
                    x + joint_radius,
                    y + joint_radius,
                ),
                fill=(255, 176, 0),
                outline=(20, 20, 20),
                width=max(1, line_width // 2),
            )

    return result


def detect_pose(image: Image.Image) -> Image.Image | None:
    """使用 MediaPipe Tasks 偵測姿勢；若沒有偵測到人體則回傳 None。"""
    try:
        import mediapipe as mp
    except ImportError as error:
        raise RuntimeError(
            "找不到 MediaPipe，請在目前的 Python 環境安裝 mediapipe。"
        ) from error

    model_path = ensure_model_file()
    landmarker = get_pose_landmarker(str(model_path))
    image_data = np.array(image.convert("RGB"), dtype=np.uint8)
    mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=image_data)
    result = landmarker.detect(mp_image)

    if not result.pose_landmarks:
        return None
    return draw_pose(image, result.pose_landmarks[0])


st.set_page_config(page_title="人體骨架偵測", page_icon="🧍", layout="wide")
st.title("人體骨架偵測")
st.write("載入一張圖片，比較原圖與 MediaPipe 人體骨架偵測結果。")

uploaded_file = st.file_uploader(
    "載入圖片",
    type=("jpg", "jpeg", "png", "webp", "bmp"),
    accept_multiple_files=False,
)

if uploaded_file is None:
    st.info("請按「載入圖片」並選擇一張圖片。")
else:
    try:
        original_image = Image.open(uploaded_file).convert("RGB")
    except (UnidentifiedImageError, OSError):
        st.error("無法讀取這個檔案，請選擇有效的圖片。")
    else:
        st.divider()
        left_column, right_column = st.columns(2, gap="large")

        with left_column:
            st.subheader("原始圖片")
            st.image(original_image, use_container_width=True)

        with right_column:
            st.subheader("人體骨架偵測")
            result_slot = st.empty()
            result_slot.image(original_image, use_container_width=True)

            try:
                with st.spinner("正在偵測人體骨架…"):
                    detected_image = detect_pose(original_image)
            except (RuntimeError, OSError, ValueError) as error:
                st.error(str(error))
            except Exception as error:  # 顯示模型或推論期間的 MediaPipe 錯誤
                st.error(f"人體骨架偵測失敗：{error}")
            else:
                if detected_image is None:
                    st.warning("這張圖片中沒有偵測到人體，右側先顯示原始圖片。")
                else:
                    result_slot.image(detected_image, use_container_width=True)
