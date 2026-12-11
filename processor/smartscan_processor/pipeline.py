"""Verarbeitung eines Scan-Jobs: Leerseiten → Bildaufbereitung → PDF → OCR → Ablage."""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timezone

import cv2
import img2pdf
import numpy as np
from PIL import Image

from smartscan_common import naming, targets
from smartscan_common.client import ControllerClient

from .blank import ALGO_VERSION, BlankParams, analyze, ocr_has_text

log = logging.getLogger("smartscan.pipeline")


class JobCancelled(Exception):
    pass


class Pipeline:
    def __init__(self, client: ControllerClient, job: dict, work_root: str, ocr_jobs: int = 2):
        self.c = client
        self.job = job
        self.jid = job["id"]
        self.settings = job["settings"]
        self.work = tempfile.mkdtemp(prefix=f"job-{self.jid[:8]}-", dir=work_root)
        self.ocr_jobs = ocr_jobs

    # ------------------------------------------------------------ helpers
    def progress(self, step: str, percent: float, message: str = "", level: str = "info"):
        try:
            r = self.c.request("POST", f"/api/worker/jobs/{self.jid}/progress",
                               json={"step": step, "percent": round(percent, 1), "message": message, "level": level})
            if r.status_code == 409:
                raise JobCancelled()
        except JobCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("Fortschritt konnte nicht gemeldet werden: %s", exc)

    # --------------------------------------------------------------- main
    def run(self):
        try:
            self._run()
        except JobCancelled:
            log.info("Job %s wurde abgebrochen", self.jid)
        except Exception as exc:  # noqa: BLE001
            log.exception("Job %s fehlgeschlagen", self.jid)
            try:
                self.c.post_json(f"/api/worker/jobs/{self.jid}/fail", {"error": f"{type(exc).__name__}: {exc}"},
                                 retries=3)
            except Exception:  # noqa: BLE001
                pass
        finally:
            shutil.rmtree(self.work, ignore_errors=True)

    def _run(self):
        t0 = time.time()
        scan = self.settings.get("scan", {})
        proc = self.settings.get("processing", {})
        blank_cfg = self.settings.get("blank", {})
        dpi = int(self.job.get("dpi") or scan.get("resolution") or 300)
        pages = sorted(self.job["pages"], key=lambda p: p["index"])
        if not pages:
            raise RuntimeError("Job enthält keine Seiten")

        # 1) Seiten laden
        self.progress("download", 0, f"{len(pages)} Seiten werden geladen")
        for i, p in enumerate(pages):
            r = self.c.request("GET", f"/api/worker/jobs/{self.jid}/pages/{p['index']}", retries=3, timeout=120)
            r.raise_for_status()
            p["file"] = os.path.join(self.work, f"raw_{p['index']:04d}{_ext(r.headers.get('content-type'))}")
            with open(p["file"], "wb") as fh:
                fh.write(r.content)
            self.progress("download", 100 * (i + 1) / len(pages))

        # 2) Leerseiten / Trennblätter analysieren
        duplex = scan.get("duplex", "auto")
        split = proc.get("split", "none")
        params = BlankParams.from_profile(blank_cfg)
        check_fronts = bool(blank_cfg.get("check_fronts"))
        lang = proc.get("languages") or "deu+eng"
        analysis_payload = []
        files = {}
        self.progress("analyse", 0, "Leerseiten-Erkennung läuft")
        for i, p in enumerate(pages):
            img = cv2.imread(p["file"], cv2.IMREAD_UNCHANGED)
            if img is None:
                raise RuntimeError(f"Seite {p['index']} ist kein lesbares Bild")
            if img.ndim == 3 and img.shape[2] == 4:
                img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
            p["shape"] = img.shape
            analyse_this = (
                (duplex == "auto" and (p.get("side") == "back" or check_fronts))
                or split == "blank_sheet"
            )
            entry = {"index": p["index"], "analysed": analyse_this}
            if analyse_this:
                res, overlay = analyze(img, dpi, params)
                entry.update(res.to_dict())
                if res.blank and res.uncertain and params.ocr_verify:
                    has_text, words = ocr_has_text(img, dpi, lang)
                    entry["metrics"]["ocr_words"] = words
                    if has_text:
                        entry["blank"] = False
                        entry["reason"] += f"; OCR fand {words} Wörter → behalten"
                files[f"overlay_{p['index']}"] = (f"overlay_{p['index']}.jpg", _jpeg(overlay, 85), "image/jpeg")
            else:
                entry.update({"blank": False, "uncertain": False, "reason": "nicht geprüft", "metrics": {}})
            files[f"thumb_{p['index']}"] = (f"thumb_{p['index']}.jpg", _jpeg(_thumb(img), 85), "image/jpeg")
            p["blank"] = entry["blank"]
            override = p.get("override")
            if override == "keep":
                p["keep"] = True
            elif override == "remove":
                p["keep"] = False
            else:
                p["keep"] = not (entry["blank"] and duplex == "auto" and (p.get("side") == "back" or check_fronts))
            entry["keep"] = p["keep"]
            analysis_payload.append(entry)
            self.progress("analyse", 100 * (i + 1) / len(pages))
        analysis_meta = {"algorithm": ALGO_VERSION, "params": params.__dict__, "dpi": dpi, "pages": analysis_payload}
        r = self.c.request("POST", f"/api/worker/jobs/{self.jid}/analysis", retries=3, timeout=120,
                           data={"analysis": json.dumps(analysis_meta)}, files=files)
        r.raise_for_status()
        kept = sum(1 for p in pages if p["keep"])
        self.progress("analyse", 100, f"{kept} von {len(pages)} Seiten werden übernommen")

        # 3) In Dokumente aufteilen
        docs = self._split(pages, split, duplex)
        docs = [d for d in docs if d]
        if not docs:
            raise RuntimeError("Nach dem Entfernen leerer Seiten ist nichts übrig geblieben")

        # 4) PDFs bauen
        color = scan.get("color", "bw")
        results = []
        # Zeitstempel in lokaler Zeit des Containers (TZ) für Dateinamen
        now = datetime.fromisoformat(self.job["created_at"]).replace(tzinfo=timezone.utc).astimezone()
        for n, doc in enumerate(docs, start=1):
            self.progress("pdf", 100 * (n - 1) / len(docs), f"Dokument {n}/{len(docs)}: Bilder aufbereiten")
            imgs = []
            for p in doc:
                imgs.append(self._prepare_image(p, color, dpi, proc))
            raw_pdf = os.path.join(self.work, f"doc{n}_raw.pdf")
            with open(raw_pdf, "wb") as fh:
                fh.write(img2pdf.convert(imgs, layout_fun=img2pdf.default_layout_fun))
            final = os.path.join(self.work, f"doc{n}.pdf")
            if proc.get("ocr", True) or proc.get("deskew") or proc.get("rotate"):
                self.progress("ocr", 100 * (n - 1) / len(docs), f"Dokument {n}/{len(docs)}: OCR läuft")
                self._ocrmypdf(raw_pdf, final, proc)
            else:
                shutil.move(raw_pdf, final)
            name = naming.render_filename(self.settings.get("output", {}).get("filename") or "{date}_{time}_{profile}",
                                          now=now, profile=self.job["profile_name"], scanner=self.job["scanner_name"],
                                          job=self.jid, pages=len(doc), n=n)
            if len(docs) > 1 and "{n}" not in (self.settings.get("output", {}).get("filename") or ""):
                stem, ext = os.path.splitext(name)
                name = f"{stem}_{n:02d}{ext}"
            results.append({"n": n, "file": final, "filename": name, "pages": len(doc)})
        self.progress("ocr", 100, "PDF(s) erstellt")

        # 5) Ergebnis an Controller (Archiv/Download)
        up_files = {f"doc_{d['n']}": (d["filename"], open(d["file"], "rb"), "application/pdf") for d in results}
        try:
            r = self.c.request("POST", f"/api/worker/jobs/{self.jid}/documents", retries=2, timeout=300,
                               data={"documents": json.dumps([{k: v for k, v in d.items() if k != "file"}
                                                              for d in results])}, files=up_files)
            r.raise_for_status()
        finally:
            for f in up_files.values():
                f[1].close()

        # 6) Ablage in alle Ziele
        deliveries = []
        tlist = self.job.get("targets", [])
        total = max(1, len(tlist) * len(results))
        done = 0
        for t in tlist:
            for d in results:
                self.progress("delivery", 100 * done / total, f"{d['filename']} → {t['name']}")
                folder = naming.render(t.get("path") or "", now=now, profile=self.job["profile_name"],
                                       scanner=self.job["scanner_name"], job=self.jid, pages=d["pages"], n=d["n"])
                entry = {"target_id": t["id"], "target": t["name"], "document": d["filename"]}
                for attempt in range(3):
                    try:
                        loc = targets.get(t["type"]).upload(t["config"], d["file"], folder, d["filename"])
                        entry.update(ok=True, location=loc)
                        break
                    except Exception as exc:  # noqa: BLE001
                        entry.update(ok=False, error=f"{type(exc).__name__}: {exc}")
                        time.sleep(2 * (attempt + 1))
                deliveries.append(entry)
                done += 1
                self.progress("delivery", 100 * done / total,
                              ("✓ " if entry["ok"] else "✗ ") + f"{t['name']}: " + (entry.get("location") or entry.get("error", "")),
                              level="info" if entry["ok"] else "error")

        self.c.post_json(f"/api/worker/jobs/{self.jid}/complete",
                         {"deliveries": deliveries, "documents": len(results), "pages_kept": kept,
                          "duration_s": round(time.time() - t0, 1)}, retries=5)

    # ---------------------------------------------------------- Aufteilen
    @staticmethod
    def _split(pages, split, duplex):
        if split != "blank_sheet":
            return [[p for p in pages if p["keep"]]]
        # Ein Blatt = (Vorderseite, Rückseite) bzw. nur Vorderseite bei Simplex.
        sheets: dict[int, list] = {}
        for p in pages:
            sheets.setdefault(p.get("sheet", p["index"]), []).append(p)
        docs, cur = [], []
        for sheet_no in sorted(sheets):
            sheet = sheets[sheet_no]
            if all(p.get("blank") and p.get("override") != "keep" for p in sheet):
                if cur:
                    docs.append(cur)
                cur = []
                continue
            cur.extend(p for p in sheet if p["keep"])
        if cur:
            docs.append(cur)
        return docs

    # ------------------------------------------------- Bildaufbereitung
    def _prepare_image(self, p, color, dpi, proc) -> str:
        img = cv2.imread(p["file"], cv2.IMREAD_UNCHANGED)
        if img.ndim == 3 and img.shape[2] == 4:
            img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
        out_base = os.path.join(self.work, f"page_{p['index']:04d}")
        q = int(proc.get("jpeg_quality") or 80)
        is_bilevel = img.ndim == 2 and len(np.unique(img[::17, ::17])) <= 2
        if color == "bw" and not is_bilevel:
            bw = binarize(img, dpi)
            path = out_base + ".png"
            Image.fromarray(bw).convert("1").save(path, dpi=(dpi, dpi))
        elif is_bilevel:
            path = out_base + ".png"
            Image.fromarray(img).convert("1").save(path, dpi=(dpi, dpi))
        elif color == "gray" or img.ndim == 2:
            g = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            path = out_base + ".jpg"
            Image.fromarray(g).save(path, quality=q, dpi=(dpi, dpi))
        else:
            path = out_base + ".jpg"
            Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)).save(path, quality=q, dpi=(dpi, dpi))
        return path

    def _ocrmypdf(self, src, dst, proc):
        cmd = ["ocrmypdf", "--jobs", str(self.ocr_jobs), "--output-type", "pdfa" if proc.get("pdfa", True) else "pdf",
               "--optimize", str(int(proc.get("optimize", 1)))]
        if proc.get("ocr", True):
            cmd += ["-l", proc.get("languages") or "deu+eng"]
        else:
            cmd += ["--tesseract-timeout", "0"]  # nur Vorverarbeitung, kein Text
        if proc.get("deskew", True):
            cmd.append("--deskew")
        if proc.get("rotate", True):
            cmd += ["--rotate-pages", "--rotate-pages-threshold", "5"]
        if proc.get("clean"):
            cmd.append("--clean")
        cmd += [src, dst]
        log.info("OCR: %s", " ".join(cmd))
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode not in (0, 10):  # 10 = PDF/A-Konvertierung nur teilweise, PDF ist trotzdem ok
            raise RuntimeError(f"ocrmypdf Fehler {r.returncode}: {r.stderr[-800:]}")


def binarize(img: np.ndarray, dpi: int) -> np.ndarray:
    """Graustufen → Schwarz/Weiß mit Hintergrundausgleich (besser als Hardware-Lineart:
    weniger Durchscheinen, sauberere Kanten, bessere OCR)."""
    g = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(g, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (max(3, dpi // 20) | 1,) * 2)
    bg = cv2.medianBlur(cv2.morphologyEx(small, cv2.MORPH_CLOSE, k), 5)
    bg = cv2.resize(bg, (g.shape[1], g.shape[0]), interpolation=cv2.INTER_LINEAR)
    norm = cv2.divide(g, np.maximum(bg, 1), scale=255)
    block = max(15, (dpi // 10) | 1)
    adaptive = cv2.adaptiveThreshold(norm, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, block, 15)
    # Nur wirklich dunkle Pixel schwarz lassen (unterdrückt Rauschen in weißen Flächen)
    out = np.where((adaptive == 0) & (norm < 200), 0, 255).astype(np.uint8)
    return out


def _thumb(img: np.ndarray, width: int = 420) -> np.ndarray:
    h, w = img.shape[:2]
    f = width / float(w)
    return cv2.resize(img, (width, max(1, int(h * f))), interpolation=cv2.INTER_AREA)


def _jpeg(img: np.ndarray | None, quality: int) -> bytes:
    if img is None:
        return b""
    if img.shape[1] > 900:
        img = _thumb(img, 900)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    return buf.tobytes() if ok else b""


def _ext(content_type: str | None) -> str:
    return {"image/png": ".png", "image/tiff": ".tif", "image/jpeg": ".jpg"}.get((content_type or "").split(";")[0],
                                                                              ".png")
