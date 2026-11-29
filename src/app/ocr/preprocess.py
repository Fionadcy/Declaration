"""图像预处理、质量指标、脱敏与裁剪。"""

from __future__ import annotations

import io
import re
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw

_ID_RE = re.compile(r"\b\d{17}[\dXx]\b")
_BANK_RE = re.compile(r"\b\d{16,19}\b")
_PHONE_RE = re.compile(r"\b1[3-9]\d{9}\b")
_PII_PATTERNS = (_ID_RE, _BANK_RE, _PHONE_RE)


def pil_to_np(image: Image.Image) -> np.ndarray:
    return np.array(image.convert("RGB"))


def np_to_png(image: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(image).save(buffer, format="PNG")
    return buffer.getvalue()


def laplacian_var(image: np.ndarray) -> float:
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def glare_ratio(image: np.ndarray, threshold: int = 245) -> float:
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    return float(np.mean(gray >= threshold))


def estimate_skew(image: np.ndarray) -> float:
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    height, width = gray.shape
    scale = 800 / max(width, 1)
    small = cv2.resize(gray, (max(int(width * scale), 1), max(int(height * scale), 1)))
    _, binary = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    h, w = binary.shape
    center = (w / 2, h / 2)
    best_angle, best_score = 0.0, -1.0
    for angle in np.arange(-8.0, 8.5, 0.5):
        matrix = cv2.getRotationMatrix2D(center, float(angle), 1.0)
        rotated = cv2.warpAffine(binary, matrix, (w, h), flags=cv2.INTER_NEAREST)
        score = float(rotated.sum(axis=1).var())
        if score > best_score:
            best_score, best_angle = score, float(angle)
    return best_angle


def quality_report(
    image: np.ndarray,
    *,
    page: int,
    mean_confidence: float | None,
    block_count: int,
) -> dict[str, Any]:
    return {
        "page": page,
        "mean_confidence": mean_confidence,
        "blur_score": laplacian_var(image),
        "glare_ratio": glare_ratio(image),
        "rotation": estimate_skew(image),
        "block_count": block_count,
        "width": int(image.shape[1]),
        "height": int(image.shape[0]),
    }


def redact_pii(image: np.ndarray, blocks: list[dict[str, Any]]) -> np.ndarray:
    """把 OCR 块中匹配身份证/银行卡/手机号的区域涂灰，返回新图。"""
    pil = Image.fromarray(image).convert("RGB")
    draw = ImageDraw.Draw(pil)
    for block in blocks:
        text = str(block.get("text") or "")
        if not any(pattern.search(text) for pattern in _PII_PATTERNS):
            continue
        bbox = block.get("bbox") or {}
        try:
            x0 = float(bbox["x0"])
            y0 = float(bbox["y0"])
            x1 = float(bbox["x1"])
            y1 = float(bbox["y1"])
        except (KeyError, TypeError, ValueError):
            continue
        draw.rectangle([x0 - 2, y0 - 2, x1 + 2, y1 + 2], fill=(210, 210, 210))
        draw.rectangle([x0 - 2, y0 - 2, x1 + 2, y1 + 2], outline=(150, 150, 150))
    return pil_to_np(pil)


def crop_image(image: np.ndarray, bbox: dict[str, Any], pad: int = 10) -> np.ndarray:
    height, width = image.shape[:2]
    x0 = max(int(float(bbox.get("x0", 0))) - pad, 0)
    y0 = max(int(float(bbox.get("y0", 0))) - pad, 0)
    x1 = min(int(float(bbox.get("x1", width))) + pad, width)
    y1 = min(int(float(bbox.get("y1", height))) + pad, height)
    if x1 <= x0 or y1 <= y0:
        return image
    return image[y0:y1, x0:x1].copy()
