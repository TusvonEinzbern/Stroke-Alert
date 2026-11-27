"""Pure-stdlib deliverable & media inspectors for HealthGuard AI E2E tests."""

from __future__ import annotations

import csv
import hashlib
import io
import os
import posixpath
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
import zlib
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np


def _col_letters_to_index(col_ref: str) -> int:
    idx = 0
    for ch in col_ref:
        if ch.isalpha():
            idx = idx * 26 + (ord(ch.upper()) - ord("A") + 1)
    return max(0, idx - 1)


def _split_cell_ref(ref: str) -> Tuple[int, int]:
    m = re.match(r"^([A-Za-z]+)(\d+)$", ref or "")
    if not m:
        return (0, 0)
    return (int(m.group(2)) - 1, _col_letters_to_index(m.group(1)))


def inspect_xlsx(path: str) -> Dict[str, Any]:
    """
    Pure-stdlib OOXML .xlsx inspector (zipfile + xml.etree.ElementTree).
    Optionally cross-checks via openpyxl if installed.
    """
    if not os.path.isfile(path):
        raise FileNotFoundError(f"XLSX file not found: {path}")

    with zipfile.ZipFile(path, "r") as zf:
        bad_member = zf.testzip()
        if bad_member is not None:
            raise ValueError(f"Corrupt ZIP member in XLSX: {bad_member}")
        names = set(zf.namelist())
        required = {"[Content_Types].xml", "xl/workbook.xml"}
        missing = required - names
        if missing:
            raise ValueError(f"Missing OOXML parts in XLSX: {sorted(missing)}")

        shared_strings: List[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.iter():
                if si.tag.endswith("}si") or si.tag == "si":
                    parts = [t.text or "" for t in si.iter() if t.tag.endswith("}t") or t.tag == "t"]
                    shared_strings.append("".join(parts))

        rel_targets: Dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in names:
            rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
            for rel in rels_root:
                rid = rel.attrib.get("Id", "")
                target = rel.attrib.get("Target", "")
                if rid and target:
                    t_stripped = target.lstrip("/")
                    if t_stripped.startswith("xl/"):
                        norm_t = posixpath.normpath(t_stripped)
                    else:
                        norm_t = posixpath.normpath(posixpath.join("xl", t_stripped))
                    rel_targets[rid] = norm_t

        fallback_sheet_files = sorted(
            [n for n in names if re.match(r"^xl/worksheets/sheet\d+\.xml$", n)],
            key=lambda s: int(re.search(r"(\d+)\.xml$", s).group(1)),
        )

        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        sheet_names: List[str] = []
        sheet_files: List[str] = []
        for idx, elem in enumerate(wb_root.iter()):
            if elem.tag.endswith("}sheet") or elem.tag == "sheet":
                sname = elem.attrib.get("name", f"Sheet{len(sheet_names) + 1}")
                sheet_names.append(sname)
                rid = ""
                for attr_k, attr_v in elem.attrib.items():
                    if attr_k == "r:id" or attr_k.endswith("}id"):
                        rid = attr_v
                        break
                resolved = rel_targets.get(rid, "") if rid else ""
                if resolved and resolved in names:
                    sheet_files.append(resolved)
                elif idx < len(fallback_sheet_files):
                    sheet_files.append(fallback_sheet_files[idx])

        if not sheet_files:
            sheet_files = fallback_sheet_files
        if not sheet_files:
            raise ValueError("Missing OOXML parts in XLSX: ['xl/worksheets/sheet1.xml']")

        sheets: Dict[str, List[List[str]]] = {}
        for idx, sfile in enumerate(sheet_files):
            sname = sheet_names[idx] if idx < len(sheet_names) else os.path.basename(sfile)
            s_root = ET.fromstring(zf.read(sfile))
            row_map: Dict[int, Dict[int, str]] = {}
            max_row = 0
            max_col = 0
            for c_elem in s_root.iter():
                if not (c_elem.tag.endswith("}c") or c_elem.tag == "c"):
                    continue
                ref = c_elem.attrib.get("r", "")
                r_idx, c_idx = _split_cell_ref(ref)
                ctype = c_elem.attrib.get("t", "")
                val = ""
                if ctype == "inlineStr":
                    val = "".join(
                        t.text or ""
                        for t in c_elem.iter()
                        if t.tag.endswith("}t") or t.tag == "t"
                    )
                else:
                    v_node = None
                    for child in c_elem:
                        if child.tag.endswith("}v") or child.tag == "v":
                            v_node = child
                            break
                    raw_v = (v_node.text or "") if v_node is not None else ""
                    if ctype == "s" and raw_v.isdigit():
                        s_i = int(raw_v)
                        val = shared_strings[s_i] if 0 <= s_i < len(shared_strings) else raw_v
                    else:
                        val = raw_v

                row_map.setdefault(r_idx, {})[c_idx] = val
                max_row = max(max_row, r_idx + 1)
                max_col = max(max_col, c_idx + 1)

            grid: List[List[str]] = []
            for r_i in range(max_row):
                row_vals = [row_map.get(r_i, {}).get(c_i, "") for c_i in range(max_col)]
                if any(str(x).strip() != "" for x in row_vals):
                    grid.append(row_vals)
            sheets[sname] = grid

    # Optional cross-check with openpyxl if ever installed
    try:
        import openpyxl  # type: ignore

        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
        wb.close()
    except ModuleNotFoundError:
        pass

    return {
        "sheet_names": sheet_names,
        "sheets": sheets,
        "has_shared_strings": "xl/sharedStrings.xml" in names,
    }


def inspect_pptx(path: str) -> Dict[str, Any]:
    """
    Pure-stdlib OOXML .pptx inspector (zipfile + xml.etree.ElementTree).
    Optionally cross-checks via python-pptx if installed.
    """
    if not os.path.isfile(path):
        raise FileNotFoundError(f"PPTX file not found: {path}")

    with zipfile.ZipFile(path, "r") as zf:
        bad_member = zf.testzip()
        if bad_member is not None:
            raise ValueError(f"Corrupt ZIP member in PPTX: {bad_member}")
        names = set(zf.namelist())
        required = {"[Content_Types].xml", "ppt/presentation.xml"}
        missing = required - names
        if missing:
            raise ValueError(f"Missing OOXML parts in PPTX: {sorted(missing)}")

        slide_files = sorted(
            [n for n in names if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
            key=lambda s: int(re.search(r"slide(\d+)\.xml$", s).group(1)),
        )

        slides_text: List[str] = []
        table_count = 0
        has_video_xml = False

        for sf in slide_files:
            root = ET.fromstring(zf.read(sf))
            texts: List[str] = []
            for elem in root.iter():
                if elem.tag.endswith("}t") or elem.tag == "t":
                    if elem.text:
                        texts.append(elem.text)
                elif elem.tag.endswith("}tbl") or elem.tag == "tbl":
                    table_count += 1
                elif elem.tag.endswith("}videoFile") or elem.tag.endswith("}media"):
                    has_video_xml = True
            slides_text.append(" ".join(texts))

        media_files = {}
        for n in sorted(names):
            if n.startswith("ppt/media/") and not n.endswith("/"):
                media_files[n] = zf.getinfo(n).file_size

        image_media = [
            n
            for n in media_files
            if n.lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"))
        ]
        video_rels: List[Dict[str, str]] = []
        for n in sorted(names):
            if re.match(r"^ppt/slides/_rels/slide\d+\.xml\.rels$", n):
                rel_root = ET.fromstring(zf.read(n))
                for rel in rel_root:
                    rtype = rel.attrib.get("Type", "")
                    if rtype.endswith("/video") or rtype.endswith("/media"):
                        video_rels.append(
                            {
                                "rels_part": n,
                                "type": rtype,
                                "target": rel.attrib.get("Target", ""),
                                "target_mode": rel.attrib.get("TargetMode", "Internal"),
                            }
                        )

    try:
        import pptx  # type: ignore

        _ = pptx.Presentation(path)
    except ModuleNotFoundError:
        pass

    return {
        "slide_count": len(slide_files),
        "slides_text": slides_text,
        "full_text": "\n".join(slides_text),
        "table_count": table_count,
        "media_files": media_files,
        "image_media": image_media,
        "video_rels": video_rels,
        "has_video_xml": has_video_xml,
    }


def inspect_pdf(path: str) -> Dict[str, Any]:
    """
    Pure-stdlib PDF inspector supporting FlateDecode /ObjStm page counting and stream text scan.
    Enhances text extraction if pypdf or fitz is installed.
    """
    if not os.path.isfile(path):
        raise FileNotFoundError(f"PDF file not found: {path}")

    with open(path, "rb") as f:
        raw = f.read()

    has_header = raw.startswith(b"%PDF-")
    has_eof = b"%%EOF" in raw[-1024:]

    decompressed_chunks: List[bytes] = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.S):
        payload = m.group(1)
        for cand in (payload, payload.strip(b"\r\n")):
            try:
                decompressed_chunks.append(zlib.decompress(cand))
                break
            except Exception:
                continue

    combined_bytes = raw + b"\n" + b"\n".join(decompressed_chunks)
    page_count = len(re.findall(rb"/Type\s*/Page(?![a-zA-Z])", combined_bytes))

    # Extract readable ASCII/UTF-8 fragments from non-font decompressed content/object streams
    non_font_streams = [
        d for d in decompressed_chunks if b"%!PS-AdobeFont" not in d and b"currentfile eexec" not in d
    ]
    text_source_bytes = b"\n".join(non_font_streams) if non_font_streams else combined_bytes
    text_fragments: List[str] = [
        text_source_bytes.decode("latin-1", errors="ignore"),
        text_source_bytes.decode("utf-8", errors="ignore"),
    ]

    # Optional cross-check / enhanced extraction if pypdf or fitz is installed
    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(path)
        page_count = max(page_count, len(reader.pages))
        for page in reader.pages:
            t = page.extract_text() or ""
            if t:
                text_fragments.append(t)
    except ModuleNotFoundError:
        pass
    except Exception:
        pass

    try:
        import fitz  # type: ignore

        doc = fitz.open(path)
        page_count = max(page_count, len(doc))
        for page in doc:
            t = page.get_text() or ""
            if t:
                text_fragments.append(t)
        doc.close()
    except ModuleNotFoundError:
        pass
    except Exception:
        pass

    return {
        "size": len(raw),
        "has_header": has_header,
        "has_eof": has_eof,
        "page_count": page_count,
        "decompressed_stream_count": len(decompressed_chunks),
        "combined_bytes": combined_bytes,
        "extracted_text": "\n".join(text_fragments),
    }


def conditional_pdflatex_compile(tex_path: str, report_dir: str) -> Optional[Dict[str, Any]]:
    """Run pdflatex in an isolated temp copy ONLY if pdflatex exists on PATH."""
    exe = shutil.which("pdflatex")
    if not exe:
        return None

    with tempfile.TemporaryDirectory(prefix="hg_tex_") as tmp:
        src_dir = os.path.dirname(os.path.abspath(tex_path))
        base = os.path.basename(tex_path)
        shutil.copy2(tex_path, os.path.join(tmp, base))
        images_src = os.path.join(report_dir, "images")
        if os.path.isdir(images_src):
            shutil.copytree(images_src, os.path.join(tmp, "images"), dirs_exist_ok=True)
        elif os.path.isdir(os.path.join(src_dir, "images")):
            shutil.copytree(os.path.join(src_dir, "images"), os.path.join(tmp, "images"), dirs_exist_ok=True)

        proc = subprocess.run(
            [exe, "-interaction=nonstopmode", "-halt-on-error", base],
            cwd=tmp,
            capture_output=True,
            text=True,
            timeout=90,
        )
        return {
            "returncode": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
        }


def inspect_csv(path: str) -> Dict[str, Any]:
    """Pure-stdlib CSV inspector checking UTF-8 BOM and parsing rows."""
    with open(path, "rb") as fb:
        raw = fb.read()
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text, newline="")))
    header = rows[0] if rows else []
    data_rows = rows[1:] if len(rows) > 1 else []
    return {
        "has_bom": has_bom,
        "header": header,
        "rows": data_rows,
        "all_rows": rows,
    }


def inspect_mp4(
    path: str,
    *,
    sample_frames: int = 12,
    run_pose: bool = False,
    pose_estimator: Any = None,
) -> Dict[str, Any]:
    """Inspect MP4 readability, FPS, resolution, variance, inter-frame diff, and optional MediaPipe poses."""
    if not os.path.isfile(path):
        raise FileNotFoundError(f"MP4 file not found: {path}")

    size = os.path.getsize(path)
    cap = cv2.VideoCapture(path)
    if not cap or not cap.isOpened():
        if cap:
            cap.release()
        return {
            "size": size,
            "is_opened": False,
            "fps": 0.0,
            "frame_count": 0,
            "duration": 0.0,
            "width": 0,
            "height": 0,
            "sampled_count": 0,
            "min_std": 0.0,
            "moving_pairs": 0,
            "total_pairs": 0,
            "pose_detected": 0,
            "postures": [],
        }

    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        duration = (frame_count / fps) if fps > 0 else 0.0

        total = max(1, frame_count)
        n_samples = max(1, min(sample_frames, total))
        indices = [int(i * (total - 1) / max(1, n_samples - 1)) for i in range(n_samples)] if n_samples > 1 else [0]

        sampled: List[np.ndarray] = []
        for idx in indices:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frm = cap.read()
            if ok and frm is not None and frm.size > 0:
                sampled.append(frm)

        stds = [float(np.std(f)) for f in sampled]
        min_std = min(stds) if stds else 0.0

        moving_pairs = 0
        total_pairs = max(0, len(sampled) - 1)
        for i in range(total_pairs):
            diff = float(np.mean(np.abs(sampled[i + 1].astype(np.float32) - sampled[i].astype(np.float32))))
            if diff > 1.0:
                moving_pairs += 1

        pose_detected = 0
        postures: List[str] = []
        if run_pose and pose_estimator is not None:
            pose_estimator.reset()
            for frm in sampled:
                pd = pose_estimator.process_frame(frm)
                if pd and pd.is_detected:
                    pose_detected += 1
                    postures.append(pd.posture)

        return {
            "size": size,
            "is_opened": True,
            "fps": fps,
            "frame_count": frame_count,
            "duration": duration,
            "width": width,
            "height": height,
            "sampled_count": len(sampled),
            "min_std": min_std,
            "moving_pairs": moving_pairs,
            "total_pairs": total_pairs,
            "pose_detected": pose_detected,
            "postures": postures,
        }
    finally:
        cap.release()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _strip_tex_macros(text: str) -> str:
    plain = text
    for _ in range(5):
        new_plain = re.sub(r"\\(?:textcolor|colorbox)\{[^}]*\}\{([^{}]*)\}", r"\1", plain)
        new_plain = re.sub(r"\\[a-zA-Z]+\{([^{}]*)\}", r"\1", new_plain)
        if new_plain == plain:
            break
        plain = new_plain
    return plain


def _parse_vn_float(cell: str) -> Optional[float]:
    plain = _strip_tex_macros(cell)
    plain = plain.replace(",", ".")
    m = re.search(r"[-+]?\d+(?:\.\d+)?", plain)
    return float(m.group(0)) if m else None


def parse_weighted_score_tables(tex_text: str) -> List[Dict[str, Any]]:
    """
    Parse weighted decision tables (\\label{tab:*_score}) from bao_cao_san_pham.tex.
    Handles criteria-as-rows / candidates-as-columns (Vietnamese decimal comma or dot),
    validating weights sum, candidate totals u = sum(w_i * x_i), and \\underline winner.
    """
    tables: List[Dict[str, Any]] = []
    table_pattern = re.compile(r"\\begin\{table\}.*?\\end\{table\}", re.S)
    for tbl_match in table_pattern.finditer(tex_text):
        block = tbl_match.group(0)
        lbl_m = re.search(r"\\label\{(tab:[^}]*score[^}]*)\}", block)
        if not lbl_m:
            continue
        label = lbl_m.group(1)
        tab_m = re.search(r"\\begin\{tabular\}.*?\\end\{tabular\}", block, re.S)
        if not tab_m:
            continue
        tab_body = tab_m.group(0)
        # Drop \begin{tabular}{...} and \end{tabular}
        tab_body = re.sub(r"\\begin\{tabular\}\{[^}]*\}", "", tab_body)
        tab_body = tab_body.replace(r"\end{tabular}", "")
        # Strip LaTeX % comments (preserving escaped \%) before splitting rows
        tab_body = re.sub(r"((?:^|[^\\])(?:\\\\)*)%[^\n]*", r"\1", tab_body)

        raw_rows = [r.strip() for r in tab_body.split(r"\\") if re.search(r"(?<!\\)&", r)]
        if len(raw_rows) < 3:
            continue

        cleaned_rows: List[List[str]] = []
        for row in raw_rows:
            r_clean = re.sub(r"\\(?:hline|toprule|midrule|bottomrule)\b", "", row)
            r_clean = re.sub(r"\\rowcolor\{[^}]*\}", "", r_clean).strip()
            if re.search(r"(?<!\\)&", r_clean):
                cleaned_rows.append([c.strip() for c in re.split(r"(?<!\\)&", r_clean)])

        if len(cleaned_rows) < 3:
            continue

        header_cells = cleaned_rows[0]
        # Layout A (bao_cao_san_pham.tex): col 0 = Criterion, col 1 = Weight, cols 2..N = Candidates, last row = Total u
        if len(header_cells) >= 4 and ("Trọng số" in header_cells[1] or "w" in header_cells[1].lower()):
            cand_names = [_strip_tex_macros(c).strip() for c in header_cells[2:]]
            n_cands = len(cand_names)
            weights: List[float] = []
            cand_scores: List[List[float]] = [[] for _ in range(n_cands)]
            reported_totals: Optional[List[float]] = None
            underlined_flags: List[bool] = [False] * n_cands
            reported_weight_sum: Optional[float] = None

            for cells in cleaned_rows[1:]:
                if len(cells) < 2 + n_cands:
                    continue
                first_col = cells[0].lower()
                if "tổng điểm" in first_col or "mục tiêu" in first_col or "($u$)" in first_col:
                    reported_weight_sum = _parse_vn_float(cells[1])
                    reported_totals = [_parse_vn_float(cells[2 + j]) or 0.0 for j in range(n_cands)]
                    underlined_flags = [r"\underline{" in cells[2 + j] for j in range(n_cands)]
                else:
                    w = _parse_vn_float(cells[1])
                    if w is None:
                        continue
                    weights.append(w)
                    for j in range(n_cands):
                        sc = _parse_vn_float(cells[2 + j])
                        cand_scores[j].append(sc if sc is not None else 0.0)

            if weights and reported_totals is not None:
                candidates: List[Dict[str, Any]] = []
                for j in range(n_cands):
                    comp = sum(w * s for w, s in zip(weights, cand_scores[j]))
                    candidates.append(
                        {
                            "name": cand_names[j],
                            "scores": cand_scores[j],
                            "reported_total": reported_totals[j],
                            "computed_total": comp,
                            "is_underlined": underlined_flags[j],
                        }
                    )
                tables.append(
                    {
                        "label": label,
                        "weights": weights,
                        "weight_sum": sum(weights),
                        "reported_weight_sum": reported_weight_sum,
                        "candidates": candidates,
                    }
                )
    return tables
