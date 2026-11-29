"""PDF 文本层提取与页面渲染。"""

from __future__ import annotations

import io
from typing import Any

import numpy as np
import pymupdf


def open_pdf(data: bytes):
    return pymupdf.open(stream=data, filetype="pdf")


def page_count(data: bytes) -> int:
    with open_pdf(data) as doc:
        return doc.page_count


def text_pages(data: bytes) -> list[dict[str, Any]]:
    pages: list[dict[str, Any]] = []
    with open_pdf(data) as doc:
        for index, page in enumerate(doc):
            text = page.get_text("text") or ""
            rect = page.rect
            pages.append(
                {
                    "page": index + 1,
                    "width": float(rect.width),
                    "height": float(rect.height),
                    "text": text,
                }
            )
    return pages


def has_text_layer(pages: list[dict[str, Any]], min_chars: int = 50) -> bool:
    return sum(len(page["text"].strip()) for page in pages) >= min_chars


def render_page(data: bytes, page_index: int, dpi: int = 200) -> np.ndarray:
    with open_pdf(data) as doc:
        page = doc.load_page(page_index)
        pix = page.get_pixmap(dpi=dpi)
        channel = 3 if pix.n >= 3 else 1
        array = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        if pix.n == 4:
            array = array[:, :, :3]
        elif pix.n == 1:
            array = np.repeat(array, 3, axis=2)
        elif channel == 3:
            array = array[:, :, :3]
        return array.copy()


def search_rects(data: bytes, page_index: int, text: str) -> list[dict[str, float]]:
    with open_pdf(data) as doc:
        page = doc.load_page(page_index)
        rects = page.search_for(text) or []
        return [
            {"x0": rect.x0, "y0": rect.y0, "x1": rect.x1, "y1": rect.y1, "coordinate": "pdf"}
            for rect in rects
        ]


def pdf_page_size(data: bytes, page_index: int) -> tuple[float, float]:
    with open_pdf(data) as doc:
        rect = doc.load_page(page_index).rect
        return rect.width, rect.height


def render_page_png(data: bytes, page_index: int, dpi: int = 200) -> bytes:
    image = render_page(data, page_index, dpi=dpi)
    from PIL import Image

    buffer = io.BytesIO()
    Image.fromarray(image).save(buffer, format="PNG")
    return buffer.getvalue()


def word_blocks(data: bytes, page_index: int, dpi: int = 200) -> list[dict[str, Any]]:
    """文本层词块，坐标已从 PDF points 换算到渲染像素。"""
    scale = dpi / 72.0
    blocks: list[dict[str, Any]] = []
    with open_pdf(data) as doc:
        page = doc.load_page(page_index)
        for word in page.get_text("words") or []:
            x0, y0, x1, y1, text = word[0], word[1], word[2], word[3], word[4]
            if not str(text).strip():
                continue
            blocks.append(
                {
                    "text": str(text),
                    "bbox": {
                        "x0": x0 * scale,
                        "y0": y0 * scale,
                        "x1": x1 * scale,
                        "y1": y1 * scale,
                        "coordinate": "pixel",
                    },
                    "confidence": 0.99,
                }
            )
    return blocks
