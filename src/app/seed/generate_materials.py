"""生成人才补贴仿真材料。中文字体使用 reportlab 内置 STSong-Light CID 字体。"""

from __future__ import annotations

import hashlib
import io
import json
import random
from pathlib import Path
from typing import Any

import numpy as np
import pymupdf
import yaml
from PIL import Image, ImageFilter
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas

SEED = 20261129
SCENARIO_FILE = Path(__file__).with_name("scenarios.yaml")


def _register_font() -> None:
    try:
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    except Exception:  # noqa: BLE001 - 重复注册时忽略
        pass


def _new_canvas(path: Path) -> canvas.Canvas:
    path.parent.mkdir(parents=True, exist_ok=True)
    _register_font()
    return canvas.Canvas(str(path), pagesize=A4, invariant=1)


def _draw_lines(c: canvas.Canvas, title: str, lines: list[str], start_y: int = 780) -> None:
    c.setFont("STSong-Light", 18)
    c.drawString(60, start_y, title)
    c.setLineWidth(0.8)
    c.line(60, start_y - 12, 535, start_y - 12)
    y = start_y - 45
    c.setFont("STSong-Light", 12)
    for line in lines:
        c.drawString(70, y, line)
        y -= 26


def _application_form(path: Path, f: dict[str, Any]) -> None:
    c = _new_canvas(path)
    lines = [
        f"姓名：{f['applicant_name']}",
        f"身份证号：{f['id_number']}",
        f"手机号码：{f['phone']}",
        f"用人单位：{f['employer_name']}",
        f"岗位：{f['position']}",
        f"学历：{f['education_level']}",
        f"毕业院校：{f['school']}",
        f"专业：{f['major']}",
        f"毕业日期：{f['graduation_date']}",
        f"银行卡号：{f['bank_card_no']}",
        f"开户名：{f['bank_account_name']}",
        f"申请日期：{f['application_date']}",
        f"补贴金额（大写）：{f['subsidy_amount_cn']}",
        f"补贴金额（小写）：{f['subsidy_amount_num']}",
        "申请人签名：张伟",
        "单位盖章：江州云帆科技有限公司",
    ]
    _draw_lines(c, "江州市青年人才生活补贴申请表", lines)
    c.save()


def _degree_certificate(path: Path, f: dict[str, Any]) -> None:
    c = _new_canvas(path)
    lines = [
        f"姓名：{f['applicant_name']}",
        f"毕业院校：{f['school']}",
        f"专业：{f['major']}",
        f"学历：{f['education_level']}",
        f"毕业日期：{f['graduation_date']}",
        f"证书编号：{f['certificate_no']}",
        "兹证明上述人员已完成学业，准予毕业。",
    ]
    _draw_lines(c, "普通高等学校毕业证书", lines)
    c.save()


def _id_card(path: Path, f: dict[str, Any]) -> None:
    c = _new_canvas(path)
    c.setFont("STSong-Light", 18)
    c.drawString(60, 780, "中华人民共和国居民身份证")
    c.rect(70, 560, 470, 190)
    c.setFont("STSong-Light", 12)
    c.drawString(90, 720, f"姓名：{f['applicant_name']}")
    c.drawString(90, 690, f"公民身份号码：{f['id_number']}")
    c.drawString(90, 660, f"出生：{f['birth_date']}")
    c.drawString(90, 630, f"住址：{f['address']}")
    c.drawString(90, 600, f"有效期限：{f['id_valid_to']}")
    c.drawString(90, 575, "签发机关：江州市公安局西湖分局")
    c.save()


def _social_security(path: Path, f: dict[str, Any]) -> None:
    c = _new_canvas(path)
    c.setFont("STSong-Light", 16)
    c.drawString(60, 790, "江州市社会保险缴费证明")
    c.setFont("STSong-Light", 12)
    c.drawString(70, 750, f"姓名：{f['applicant_name']}")
    c.drawString(70, 725, f"身份证号：{f['id_number']}")
    c.drawString(70, 700, f"单位名称：{f['employer_name']}")
    c.drawString(70, 675, f"缴费月数：{f['month_count']}")
    headers = ["缴费月份", "缴费单位", "险种", "状态"]
    xs = [70, 180, 380, 470]
    y = 630
    c.setLineWidth(0.8)
    for x, header in zip(xs, headers):
        c.drawString(x, y, header)
    c.line(65, y - 8, 535, y - 8)
    y -= 28
    for month in f.get("months", []):
        values = [month, f["employer_name"], "养老/医疗/失业", "已缴"]
        for x, value in zip(xs, values):
            c.drawString(x, y, str(value))
        y -= 24
    c.drawString(70, y - 30, f"出具日期：{f['issue_date']}")
    c.drawString(70, y - 55, "经办机构：江州市社会保险管理中心")
    c.save()


def _degrade_to_scanned(src: Path, dst: Path, *, rotation: float, blur: float, glare: bool) -> None:
    doc = pymupdf.open(src)
    page = doc.load_page(0)
    width, height = page.rect.width, page.rect.height
    pix = page.get_pixmap(dpi=200)
    image = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
    doc.close()

    image = image.rotate(rotation, expand=True, fillcolor="white")
    image = image.filter(ImageFilter.GaussianBlur(radius=blur))

    array = np.asarray(image).astype(np.float32)
    if glare:
        h, w = array.shape[:2]
        yy, xx = np.mgrid[0:h, 0:w]
        cx, cy = w * 0.78, h * 0.12
        dist = np.sqrt(((xx - cx) / (w * 0.55)) ** 2 + ((yy - cy) / (h * 0.42)) ** 2)
        mask = np.clip(1.0 - dist, 0.0, 1.0) ** 2 * 0.55
        array = array * (1 - mask[..., None]) + 255 * mask[..., None]
    image = Image.fromarray(np.clip(array, 0, 255).astype(np.uint8))

    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=62)
    out = pymupdf.open()
    new_page = out.new_page(width=width, height=height)
    new_page.insert_image(new_page.rect, stream=buffer.getvalue())
    dst.parent.mkdir(parents=True, exist_ok=True)
    out.save(dst)
    out.close()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def generate_scenario(scenario: dict[str, Any], out_root: Path) -> dict[str, Any]:
    random.seed(SEED)
    np.random.seed(SEED)
    app_no = scenario["app_no"]
    out_dir = out_root / app_no
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        "app_no": app_no,
        "applicant_id": scenario["applicant_id"],
        "applicant_name": scenario["applicant_name"],
        "application_date": scenario["application_date"],
        "documents": [],
    }

    for doc_type, spec in scenario.get("documents", {}).items():
        path = out_dir / spec["file"]
        fields = spec.get("fields", {})
        if doc_type == "application_form":
            _application_form(path, fields)
        elif doc_type == "degree_certificate":
            _degree_certificate(path, fields)
        elif doc_type == "id_card":
            _id_card(path, fields)
        elif doc_type == "social_security":
            _social_security(path, fields)
        else:
            raise ValueError(f"未知文档类型: {doc_type}")

        digital = bool(spec.get("digital", True))
        if not digital:
            scanned = out_dir / f"{doc_type}_scanned.pdf"
            defects = spec.get("defects", [])
            _degrade_to_scanned(
                path,
                scanned,
                rotation=1.8 if "skew" in defects else 0.8,
                blur=1.4 if "blur" in defects else 0.6,
                glare=bool("glare" in defects),
            )
            scanned.replace(path)

        manifest["documents"].append(
            {
                "doc_type": doc_type,
                "file": str(path),
                "digital": digital,
                "sha256": _sha256(path),
                "defects": spec.get("defects", []),
            }
        )

    for doc_type, correction in scenario.get("corrections", {}).items():
        base_spec = scenario["documents"][doc_type]
        fields = dict(base_spec.get("fields", {}))
        fields.update({k: v for k, v in correction.items() if k != "file"})
        path = out_dir / correction["file"]
        if doc_type == "degree_certificate":
            _degree_certificate(path, fields)
        manifest.setdefault("corrections", []).append(
            {
                "doc_type": doc_type,
                "file": str(path),
                "sha256": _sha256(path),
            }
        )

    manifest["defects"] = scenario.get("defects", [])
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return manifest


def generate_all(out_root: Path | None = None) -> list[dict[str, Any]]:
    data = yaml.safe_load(SCENARIO_FILE.read_text(encoding="utf-8"))
    root = out_root or Path("data/demo")
    root.mkdir(parents=True, exist_ok=True)
    manifests = []
    for scenario in data.get("scenarios", []):
        manifests.append(generate_scenario(scenario, root))
    (root / "manifest.json").write_text(
        json.dumps(manifests, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return manifests


if __name__ == "__main__":
    generate_all()
    print("样例材料已生成到 data/demo")
