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
from smartscan_common.logship import job_context

from . import colormode, deskew
from .holes import remove_holes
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
        self._deskewer = None
        self._fallback_deskew = False

    # ------------------------------------------------------------ helpers
    def progress(self, step: str, percent: float, message: str = "", level: str = "info"):
        if message:
            log.log(logging.WARNING if level in ("warning", "error") else logging.INFO, "Job %s: %s", self.jid[:8], message)
        try:
            r = self.c.request("POST", f"/api/worker/jobs/{self.jid}/progress",
                               json={"step": step, "percent": round(percent, 1), "message": message, "level": level})
            if r.status_code == 409:
                raise JobCancelled()
        except JobCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            (log.debug if self.c.offline else log.warning)("Fortschritt konnte nicht gemeldet werden: %s", exc)

    # --------------------------------------------------------------- main
    def run(self):
        with job_context(self.jid):
            self._run_guarded()

    def _run_guarded(self):
        try:
            self._run()
        except JobCancelled:
            log.info("Job %s wurde abgebrochen", self.jid[:8])
        except Exception as exc:  # noqa: BLE001
            log.exception("Job %s fehlgeschlagen", self.jid[:8])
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
        self._manual_layout = any(p.get("position") is not None or p.get("split_before") is not None for p in pages)
        docs = self._apply_layout(pages, docs)   # beim Prüfen von Hand umsortiert/geteilt
        docs = [d for d in docs if d]
        if not docs:
            raise RuntimeError("Nach dem Entfernen leerer Seiten ist nichts übrig geblieben")

        # 4) Dokumente erzeugen (PDF und weitere Exportformate)
        color = scan.get("color", "bw")
        out_cfg = self.settings.get("output", {})
        formats = [f for f in (out_cfg.get("formats") or ["pdf"]) if f in EXPORT_FORMATS] or ["pdf"]
        template = out_cfg.get("filename") or "{date}_{time}_{profile}"
        need_text = "txt" in formats or naming.uses(template, "title")
        results = []
        # Zeitstempel in lokaler Zeit des Containers (TZ) für Dateinamen
        now = datetime.fromisoformat(self.job["created_at"]).replace(tzinfo=timezone.utc).astimezone()
        meta = self.job.get("meta") or {}
        base_ctx = dict(now=now, profile=self.job["profile_name"], scanner=self.job["scanner_name"], job=self.jid,
                        agent=meta.get("agent", ""), source=meta.get("source", ""), button=meta.get("button", ""),
                        function=meta.get("function"), color=color, dpi=dpi, seq=int(meta.get("seq") or 0),
                        extra=meta.get("vars") or {})
        for n, doc in enumerate(docs, start=1):
            self.progress("pdf", 100 * (n - 1) / len(docs), f"Dokument {n}/{len(docs)}: Bilder aufbereiten")
            self._fallback_deskew = False
            imgs = [self._prepare_image(p, color, dpi, proc) for p in doc]
            if color == "auto":
                modes = [p.get("auto_color", {}).get("mode", "color") for p in doc]
                self.progress("pdf", 100 * (n - 1) / len(docs), "Farbmodus automatisch – " + colormode.summary(modes))
            skews = [f"S.{i}: {p['skew']['angle']:+.2f}°" + (" (Rückseite übernommen)" if "Vorderseite" in p['skew']['reason'] else "")
                     for i, p in enumerate(doc, start=1) if p.get("skew", {}).get("applied")]
            if skews:
                self.progress("pdf", 100 * (n - 1) / len(docs), "Gerade ausgerichtet – " + ", ".join(skews))
            holes = sum(p.get("holes_removed", 0) for p in doc)
            if holes:
                self.progress("pdf", 100 * (n - 1) / len(docs), f"{holes} Lochung{'en' if holes != 1 else ''} entfernt")
            raw_pdf = os.path.join(self.work, f"doc{n}_raw.pdf")
            with open(raw_pdf, "wb") as fh:
                fh.write(img2pdf.convert(imgs, layout_fun=img2pdf.default_layout_fun))
            final = os.path.join(self.work, f"doc{n}.pdf")
            sidecar = os.path.join(self.work, f"doc{n}.txt") if need_text else None
            ran_ocr = (proc.get("ocr", True) or proc.get("deskew") or proc.get("rotate")
                       or compression(proc)["level"] != "normal")   # ocrmypdf optimiert/komprimiert auch
            if ran_ocr:
                self.progress("ocr", 100 * (n - 1) / len(docs), f"Dokument {n}/{len(docs)}: OCR läuft")
                self._ocrmypdf(raw_pdf, final, proc, sidecar)
            else:
                shutil.move(raw_pdf, final)
            rotations = pdf_rotations(final, len(doc))   # automatische Drehung je Seite (für die Prüfansicht)
            text = ""
            if sidecar and os.path.exists(sidecar):
                with open(sidecar, encoding="utf-8", errors="replace") as fh:
                    text = fh.read().replace("\f", "\n").strip()
            ctx = dict(base_ctx, pages=len(doc), n=n, title=first_line(text))
            base = naming.render_basename(template, **ctx)
            if len(docs) > 1 and not naming.uses(template, "n"):
                base = f"{base}_{n:02d}"
            files = self._export(n, base, formats, final, imgs, text, dpi, proc, out_cfg, ctx, template, ran_ocr)
            # Unterordner je Speicherziel vorberechnen (nur hier ist die erste Textzeile bekannt);
            # abgelegt wird anschließend vom Controller
            folders = {}
            for t in self.job.get("targets", []):
                try:
                    folders[str(t["id"])] = naming.render(t.get("path") or "", **ctx)
                except ValueError as exc:
                    self.progress("ocr", 100 * n / len(docs), f"Unterordner-Vorlage ungültig: {exc}", "warning")
            results.append({"n": n, "pages": len(doc), "filename": files[0]["name"], "files": files, "folders": folders,
                            "page_indices": [p["index"] for p in doc], "page_rotations": rotations})
        self.progress("ocr", 100, f"{sum(len(d['files']) for d in results)} Datei(en) erstellt")

        # 5) Ergebnis an Controller (Archiv/Download)
        handles, up_files = [], []
        try:
            meta_docs = []
            for d in results:
                entry = {"n": d["n"], "pages": d["pages"], "filename": d["filename"], "files": [], "folders": d["folders"],
                         "page_indices": d["page_indices"], "page_rotations": d["page_rotations"]}
                for i, f in enumerate(d["files"]):
                    fh = open(f["path"], "rb")
                    handles.append(fh)
                    key = f"f_{d['n']}_{i}"
                    up_files.append((key, (f["name"], fh, targets.mime(f["name"]))))
                    entry["files"].append({"key": key, "name": f["name"], "format": f["format"]})
                meta_docs.append(entry)
            r = self.c.request("POST", f"/api/worker/jobs/{self.jid}/documents", retries=2, timeout=600,
                               data={"documents": json.dumps(meta_docs)}, files=up_files)
            r.raise_for_status()
        finally:
            for fh in handles:
                fh.close()

        # 6) Ablage in die Speicherziele übernimmt der Controller
        self.c.post_json(f"/api/worker/jobs/{self.jid}/complete",
                         {"documents": len(results), "pages_kept": kept,
                          "duration_s": round(time.time() - t0, 1)}, retries=5)
        log.info("Job %s fertig: %d Dokument(e), %d von %d Seiten, %.1f s", self.jid[:8], len(results), kept, len(pages),
                 time.time() - t0)

    # ------------------------------------------------------------ Export
    def _export(self, n, base, formats, final_pdf, prepared, text, dpi, proc, out_cfg, ctx, template, ran_ocr):
        files = []
        if "pdf" in formats:
            files.append({"path": final_pdf, "name": f"{base}.pdf", "format": "pdf"})
        if "txt" in formats:
            path = os.path.join(self.work, f"out{n}.txt")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text + ("\n" if text else ""))
            if not text:
                self.progress("ocr", 100, "TXT ist leer – OCR ist im Profil deaktiviert oder fand keinen Text", "warning")
            files.append({"path": path, "name": f"{base}.txt", "format": "txt"})
        image_formats = [f for f in formats if f in ("tiff", "jpg", "png")]
        if not image_formats:
            return files
        # Bilder aus dem fertigen PDF übernehmen (begradigt/gedreht); sonst die aufbereiteten Seiten
        pages = pdf_page_images(final_pdf) if ran_ocr else None
        if not pages or len(pages) != len(prepared):
            pages = [Image.open(p) for p in prepared]
        q = int(proc.get("jpeg_quality") or 80)
        if "tiff" in image_formats:
            path = os.path.join(self.work, f"out{n}.tif")
            save_multipage_tiff(pages, path, dpi)
            files.append({"path": path, "name": f"{base}.tif", "format": "tiff"})
        per_page = []
        for fmt in [f for f in image_formats if f in ("jpg", "png")]:
            for i, im in enumerate(pages, start=1):
                if naming.uses(template, "page"):
                    pname = naming.render_basename(template, **dict(ctx, page=i))
                    if pname == base:
                        pname = f"{base}_{i:03d}"
                else:
                    pname = f"{base}_{i:03d}"
                path = os.path.join(self.work, f"out{n}_{i:03d}.{fmt}")
                if fmt == "jpg":
                    im2 = im.convert("L") if im.mode in ("1", "L", "LA", "I;16") else im.convert("RGB")
                    im2.save(path, "JPEG", quality=q, dpi=(dpi, dpi))
                else:
                    im.save(path, "PNG", dpi=(dpi, dpi))
                per_page.append({"path": path, "name": f"{pname}.{fmt}", "format": fmt})
        if per_page and out_cfg.get("zip_pages"):
            import zipfile
            path = os.path.join(self.work, f"out{n}.zip")
            with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:  # Bilder sind bereits komprimiert
                for f in per_page:
                    z.write(f["path"], f["name"])
            files.append({"path": path, "name": f"{base}.zip", "format": "zip"})
        else:
            files.extend(per_page)
        return files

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

    @staticmethod
    def _apply_layout(pages, docs):
        """Von Hand festgelegte Reihenfolge und Dokumentgrenzen (Prüfen vor dem Ablegen).

        Sobald eine Seite eine Position oder eine Grenze trägt, gilt die Vorgabe des Benutzers:
        behaltene Seiten in der Reihenfolge ``position``, neues Dokument vor jeder Seite mit
        ``split_before``. Eine Grenze auf einer entfernten Seite wandert zur nächsten behaltenen."""
        if not any(p.get("position") is not None or p.get("split_before") is not None for p in pages):
            return docs
        ordered = sorted(pages, key=lambda p: (p.get("position") if p.get("position") is not None else p["index"], p["index"]))
        out, cur, pending_split = [], [], False
        for p in ordered:
            pending_split = pending_split or bool(p.get("split_before"))
            if not p["keep"]:
                continue
            if pending_split and cur:
                out.append(cur)
                cur = []
            pending_split = False
            cur.append(p)
        if cur:
            out.append(cur)
        return out

    # ------------------------------------------------- Bildaufbereitung
    def _prepare_image(self, p, color, dpi, proc) -> str:
        img = cv2.imread(p["file"], cv2.IMREAD_UNCHANGED)
        if img.ndim == 3 and img.shape[2] == 4:
            img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
        scan = self.settings.get("scan", {})
        edge = {}
        if proc.get("edges", True):
            img = clean_edges(img, dpi, edge)   # Scannerhintergrund hinter dem Blattende / an den Seitenkanten entfernen
        if proc.get("holes", True):
            img, found = remove_holes(img, dpi)
            if found:
                p["holes_removed"] = len(found)
                log.info("Job %s, Seite %s: %d Lochung(en) entfernt %s", self.jid[:8], p["index"], len(found),
                         [(h["edge_mm"], h["circles"]) for h in found])
        if img.ndim == 3 and color in ("color", "auto") and proc.get("white_balance", True):
            img, paper_rgb = white_balance(img)
            if paper_rgb:
                log.info("Job %s, Seite %s: Weißabgleich, Papier war RGB %s", self.jid[:8], p["index"], paper_rgb)
                p["white_balance"] = paper_rgb
        if color in ("color", "gray", "auto") and proc.get("background", "normal") not in ("aus", "", None, False):
            img = lift_background(img, proc.get("background", "normal"))
        if color == "auto":
            # Je Seite: Farbe nur, wo sie gebraucht wird – sonst Graustufen oder S/W (viel kleiner)
            mode, m = colormode.classify(img, dpi, allow_gray=proc.get("auto_gray", True))
            p["auto_color"] = dict(m, mode=mode)
            log.info("Job %s, Seite %s: Farbmodus automatisch → %s %s", self.jid[:8], p["index"], mode, m)
            color = mode
            if mode != "color" and img.ndim == 3:
                img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        if proc.get("deskew", True):
            # Eigene Schräglagen-Korrektur vor OCR (vor dem Zuschnitt: die Überlänge gibt Spielraum)
            if self._deskewer is None:
                self._deskewer = deskew.SheetDeskewer()
            img, sk = self._deskewer.process(img, dpi, p)
            p["skew"] = dict(sk.dict(), applied=sk.confident and abs(sk.angle) >= deskew.MIN_ANGLE)
            log.info("Job %s, Seite %s: Schräglage %+.2f° (%s, Verhältnis %.1f, %s)", self.jid[:8], p["index"], sk.angle, sk.axis, sk.ratio, sk.reason)
            if not sk.confident:
                self._fallback_deskew = True
        if scan.get("paper") in PAPER_HEIGHT_MM and scan.get("fit_format", True):
            img = trim_bottom(img, dpi, PAPER_HEIGHT_MM[scan["paper"]], max_pad_mm=8 + edge.get("bottom_mm", 0))
        rot = int(p.get("rotate") or 0) % 360
        if rot:   # beim Prüfen von Hand gedreht (im Uhrzeigersinn) – nach Begradigen und Zuschnitt
            img = cv2.rotate(img, {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}[rot])
        out_base = os.path.join(self.work, f"page_{p['index']:04d}")
        comp = compression(proc)
        q = comp["jpeg_quality"]
        is_bilevel = img.ndim == 2 and len(np.unique(img[::17, ::17])) <= 2
        # lineart/halftone liefert der Scanner schon als S/W; konnte er das nicht (Ersatzmodus Graustufen/Farbe),
        # wird hier binarisiert – das Ergebnis bleibt S/W wie im Profil gewünscht
        if color in ("bw", "lineart", "halftone") and not is_bilevel:
            bw = binarize(img, dpi)
            path = out_base + ".png"
            Image.fromarray(bw).convert("1").save(path, dpi=(dpi, dpi))
        elif is_bilevel:
            path = out_base + ".png"
            Image.fromarray(img).convert("1").save(path, dpi=(dpi, dpi))
        else:
            # Farb-/Graustufenseiten: bei „minimal“ auf höchstens 200 dpi verkleinern (Seitengröße bleibt)
            out_dpi = dpi
            if comp["max_dpi"] and dpi > comp["max_dpi"]:
                out_dpi = comp["max_dpi"]
                img = cv2.resize(img, None, fx=out_dpi / dpi, fy=out_dpi / dpi, interpolation=cv2.INTER_AREA)
            path = out_base + ".jpg"
            if color == "gray" or img.ndim == 2:
                g = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                Image.fromarray(g).save(path, quality=q, dpi=(out_dpi, out_dpi))
            else:
                Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)).save(path, quality=q, dpi=(out_dpi, out_dpi))
        return path

    def _ocrmypdf(self, src, dst, proc, sidecar=None):
        comp = compression(proc)
        cmd = ["ocrmypdf", "--jobs", str(self.ocr_jobs), "--output-type", "pdfa" if proc.get("pdfa", True) else "pdf",
               "--optimize", str(comp["optimize"])]
        if comp["level"] != "normal":
            cmd += ["--jpeg-quality", str(comp["jpeg_quality"]), "--png-quality", str(comp["jpeg_quality"])]
        if proc.get("ocr", True):
            cmd += ["-l", proc.get("languages") or "deu+eng"]
        else:
            cmd += ["--tesseract-timeout", "0"]  # nur Vorverarbeitung, kein Text
        if proc.get("deskew", True) and getattr(self, "_fallback_deskew", False):
            cmd.append("--deskew")   # Rückfallebene nur, wenn eine Seite nicht sicher erkannt wurde
        if proc.get("rotate", True) and not getattr(self, "_manual_layout", False):
            # nach dem Prüfen gilt die Drehung des Benutzers – keine erneute automatische Drehung
            cmd += ["--rotate-pages", "--rotate-pages-threshold", "5"]
        if proc.get("clean"):
            cmd.append("--clean")
        if sidecar:
            cmd += ["--sidecar", sidecar]
        cmd += [src, dst]
        log.info("Job %s: OCR: %s", self.jid[:8], " ".join(cmd))
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode not in (0, 10):  # 10 = PDF/A-Konvertierung nur teilweise, PDF ist trotzdem ok
            raise RuntimeError(f"ocrmypdf Fehler {r.returncode}: {r.stderr[-800:]}")


EXPORT_FORMATS = ("pdf", "tiff", "jpg", "png", "txt")
# Dateigröße: normal = wie im Profil (verlustfrei optimiert, S/W als JBIG2);
# klein/minimal = stärkere JPEG-Kompression und Quantisierung, minimal rechnet Farb-/Graustufenseiten
# zusätzlich auf 200 dpi herunter. S/W-Seiten bleiben immer verlustfrei (kein „lossy JBIG2“ –
# das kann Ziffern vertauschen).
COMPRESSION = {
    "klein": {"optimize": 2, "jpeg_quality": 65, "max_dpi": None},
    "minimal": {"optimize": 3, "jpeg_quality": 50, "max_dpi": 200},
}


def compression(proc: dict) -> dict:
    c = COMPRESSION.get(proc.get("compression") or "normal")
    q = int(proc.get("jpeg_quality") or 80)
    if not c:
        return {"level": "normal", "optimize": int(proc.get("optimize", 1)), "jpeg_quality": q, "max_dpi": None}
    return {"level": proc["compression"], "optimize": c["optimize"], "jpeg_quality": min(q, c["jpeg_quality"]),
            "max_dpi": c["max_dpi"]}
PAPER_HEIGHT_MM = {"A4": 297, "A5": 210, "A6": 148, "Letter": 279.4, "Legal": 355.6}


def pdf_rotations(path: str, n: int) -> list[int]:
    """/Rotate je Seite (im Uhrzeigersinn) – ocrmypdf --rotate-pages dreht über diesen Eintrag."""
    try:
        import pikepdf
        with pikepdf.open(path) as pdf:
            rot = [int(pg.obj.get("/Rotate", 0)) % 360 for pg in pdf.pages]
        return rot if len(rot) == n else [0] * n
    except Exception:  # noqa: BLE001
        return [0] * n


def trim_bottom(img: np.ndarray, dpi: int, nominal_mm: float, max_pad_mm: float = 8) -> np.ndarray:
    """Seite auf das Nennformat bringen (z. B. exakt 297 mm bei A4).

    Leere Zugabe unter dem Nennformat entfernen, wenige fehlende Millimeter auffüllen.

    Der Agent scannt feste Formate mit etwas Zugabe (damit nichts abgeschnitten wird).
    Ist der Bereich unterhalb des Nennformats leer (Hintergrund), wird auf das Nennformat
    gekürzt; steht dort Inhalt, bleibt er bis zur letzten beschriebenen Zeile erhalten."""
    px_mm = dpi / 25.4
    h = img.shape[0]
    nominal = int(round(nominal_mm * px_mm))
    if h < nominal:
        # Etwas zu kurz (Papierende-Erkennung stoppt am echten Blattrand): bis 8 mm mit
        # Papierfarbe auffüllen, damit die Seite exakt dem Format entspricht (z. B. A4).
        if nominal - h > int(max_pad_mm * px_mm):
            return img   # deutlich kürzer = anderes Format (z. B. Beleg) → unverändert lassen
        # Einfarbig in Papierfarbe auffüllen – nicht die letzten Zeilen kopieren, sonst werden
        # Streifen oder Schatten der Blattkante mit vervielfältigt.
        from .deskew import paper_color
        pad = np.empty((nominal - h,) + img.shape[1:], img.dtype)
        pad[...] = paper_color(img)
        return np.concatenate([img, pad], axis=0)
    if h <= nominal + int(1 * px_mm):
        return img[:nominal] if h > nominal else img
    g = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    tail = g[nominal:, int(3 * px_mm): g.shape[1] - int(3 * px_mm)]   # seitliche Ränder ignorieren
    ref = np.median(g[max(0, nominal - int(20 * px_mm)):nominal])        # Papierhelligkeit kurz vor dem Ende
    dark = (tail.astype(np.int16) < ref - 60).mean(axis=1)               # Anteil dunkler Pixel je Zeile
    rows = np.where(dark > 0.002)[0]
    if rows.size == 0:
        return img[:nominal]
    end = min(h, nominal + int(rows.max() + 1 * px_mm))
    return img[:end]


def first_line(text: str, max_len: int = 60) -> str:
    """Erste aussagekräftige Textzeile (für {title} im Dateinamen)."""
    import re
    for line in (text or "").splitlines():
        line = " ".join(re.sub(r'[\\/:*?"<>|]+', " ", line).split()).strip(" .,;-_")
        if sum(ch.isalpha() for ch in line) >= 4:
            return line[:max_len].strip(" .,;-_")
    return ""


def pdf_page_images(pdf_path: str) -> list | None:
    """Seitenbilder aus dem (begradigten, ggf. gedrehten) PDF holen – je Seite das größte Bild."""
    try:
        import pikepdf
        out = []
        with pikepdf.open(pdf_path) as pdf:
            for page in pdf.pages:
                imgs = list(page.images.values())
                if not imgs:
                    return None
                raw = max(imgs, key=lambda x: int(x.get("/Width", 0)) * int(x.get("/Height", 0)))
                im = pikepdf.PdfImage(raw).as_pil_image()
                rot = int(page.obj.get("/Rotate", 0)) % 360
                if rot:
                    im = im.rotate(-rot, expand=True)
                out.append(im)
        return out
    except Exception as exc:  # noqa: BLE001
        log.info("Seitenbilder nicht aus PDF lesbar (%s) – verwende aufbereitete Seiten", exc)
        return None


def save_multipage_tiff(pages: list, path: str, dpi: int):
    conv = []
    for im in pages:
        if im.mode not in ("1", "L", "RGB"):
            im = im.convert("RGB")
        conv.append(im)
    # 1-Bit: CCITT G4 (sehr klein), sonst verlustfrei mit Deflate
    comp = "group4" if all(i.mode == "1" for i in conv) else "tiff_adobe_deflate"
    conv[0].save(path, "TIFF", save_all=True, append_images=conv[1:], compression=comp, dpi=(dpi, dpi))


def white_balance(img: np.ndarray, max_cast: float = 0.25) -> tuple[np.ndarray, tuple | None]:
    """Farbstich entfernen: Papierfarbe messen und die Kanäle so skalieren, dass das Papier neutral
    wird (diagonale Korrektur nach von Kries – Schwarz bleibt Schwarz, Farben bleiben gesättigt).

    Papier = hellste 30 % der Seite. Korrigiert wird nur, wenn das Papier hell ist und der Stich
    höchstens max_cast beträgt – deutlich farbiges Papier (gelb, rosa …) bleibt unverändert."""
    if img.ndim != 3:
        return img, None
    small = img[::4, ::4].reshape(-1, 3).astype(np.float32)
    lum = small.mean(axis=1)
    paper = np.median(small[lum >= np.percentile(lum, 70)], axis=0)   # BGR
    lo, hi = float(paper.min()), float(paper.max())
    if lo < 140 or hi / max(lo, 1) - 1 < 0.015 or hi / lo - 1 > max_cast:
        return img, None
    gains = hi / paper
    lut = np.stack([np.clip(np.arange(256) * gk, 0, 255) for gk in gains], axis=1).astype(np.uint8)  # 256×3
    out = np.empty_like(img)
    for c in range(3):
        out[..., c] = cv2.LUT(img[..., c], lut[:, c])
    return out, tuple(int(v) for v in paper[::-1])   # Papierfarbe als RGB (für das Protokoll)


BACKGROUND_DELTA = {"leicht": 25, "normal": 40, "stark": 60}


def paper_background(img: np.ndarray) -> np.ndarray | None:
    """Lokale Papierfarbe je Bildstelle (float32, gleiche Form wie img), oder None bei dunklem Papier.

    Geschätzt nur aus papierähnlichen Pixeln (hell, ungesättigt) und dazwischen weich interpoliert
    (normalisierte Faltung). Text, Logos und farbige Flächen fließen nicht ein – sie werden deshalb
    nicht „weggerechnet“, auch wenn sie groß sind. Gleicht ungleichmäßige Ausleuchtung und örtliche
    Farbstiche aus."""
    f = 0.125
    small = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA).astype(np.float32)
    g = small if small.ndim == 2 else small.mean(axis=2)
    paper = float(np.percentile(g, 85))
    if paper < 150:
        return None
    mask = (g > paper - 45)
    if small.ndim == 3:
        mask &= (small.max(axis=2) - small.min(axis=2)) < 30
    m = mask.astype(np.float32)
    sigma = max(3.0, small.shape[1] / 25)          # ≈ 8–9 mm
    num = cv2.GaussianBlur(small * (m[..., None] if small.ndim == 3 else m), (0, 0), sigma)
    den = cv2.GaussianBlur(m, (0, 0), sigma)
    den = den[..., None] if small.ndim == 3 else den
    bg = np.where(den > 0.02, num / np.maximum(den, 1e-6), paper)
    bg = np.maximum(bg, paper - 60)                 # keine absurd dunklen Schätzungen
    return cv2.resize(bg, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_LINEAR)


def lift_background(img: np.ndarray, strength: str = "normal") -> np.ndarray:
    """Papier reinweiß machen und durchscheinende Rückseiten ausblenden.

    1. Bild durch die lokale Papierfarbe teilen → Papier überall 255, ohne Schatten/Farbstich.
    2. Was danach nur wenig dunkler als Papier ist und kaum gesättigt (= Durchscheinen),
       stufenlos zu Weiß anheben. Darunter bleibt alles unverändert: Text, Bleistift,
       Textmarker und farbige Flächen."""
    delta = BACKGROUND_DELTA.get(strength)
    if not delta:
        return img
    bg = paper_background(img)
    if bg is None:
        return img   # dunkles/farbiges Papier – nicht anfassen
    norm = np.clip(img.astype(np.float32) * (255.0 / np.maximum(bg, 1)), 0, 255)
    v = norm if norm.ndim == 2 else norm.mean(axis=2)
    full, none = 255 - delta * 0.4, 255 - delta
    w = np.clip((v - none) / (full - none), 0, 1)
    w = w * w * (3 - 2 * w)                          # weicher Übergang
    if norm.ndim == 3:
        sat = norm.max(axis=2) - norm.min(axis=2)
        w *= np.clip((40 - sat) / 15.0, 0, 1)        # farbige Stellen schützen
        w = w[..., None]
    out = norm + w * (255 - norm)
    return np.clip(out, 0, 255).astype(np.uint8)


def clean_edges(img: np.ndarray, dpi: int, info: dict | None = None) -> np.ndarray:
    """Dunklen Scannerhintergrund an den Blatträndern entfernen.

    Hinter dem Blattende (und bei schmalerem oder schräg eingezogenem Papier auch seitlich)
    sieht der Scanner seinen Hintergrund. In S/W wird daraus ein schwarzer, gestreifter Balken,
    der für die Formatanpassung wie Inhalt aussieht. Erkannt werden zusammenhängende, überwiegend
    dunkle Zeilen/Spalten, die direkt an der Bildkante beginnen:
      unten  (bis 30 mm): abschneiden – die Formatanpassung ergänzt danach Papierfarbe
      oben/links/rechts (bis 8 mm): mit Papierfarbe übermalen (Seitengröße bleibt)
    Schwarze Balken im Dokument selbst bleiben unberührt, weil sie nicht an der Kante anliegen."""
    g = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h, w = g.shape
    mm = dpi / 25.4
    dark = g < 110
    win = max(1, int(mm))   # über ~1 mm glätten (Streifenmuster)

    def edge_run(frac, limit, thresh):
        """Breite des Hintergrundstreifens ab Bildrand (Pixel). Lücken bis 1,5 mm sind erlaubt –
        am Rand liegt oft ein heller Spalt, und verrauschte Streifen sind nicht durchgehend dunkel."""
        sm = np.convolve(frac, np.ones(win) / win, mode="same")
        limit = min(limit, len(sm))
        gap = int(1.5 * mm) + 1
        last = -1
        for i in range(limit):
            if sm[i] > thresh:
                last = i
            elif i - last > gap:
                break
        return last + 1
    rows = dark.mean(axis=1)
    cols = dark.mean(axis=0)
    # Unten zählt auch graues Rauschen (heller Scannerhintergrund) als Hintergrund
    rows_bg = np.maximum(rows / 0.35, (g < 200).mean(axis=1) / 0.25)
    bottom = edge_run(rows_bg[::-1], int(30 * mm), 1.0)
    top = edge_run(rows, int(8 * mm), 0.5)
    def side_runs(strip):
        """Seitenkanten zeilenweise: Länge des dunklen Laufs ab der Kante je Zeile (keilförmiger
        Hintergrund bei schräg eingezogenem Blatt). Kurze Treffer (< 4 mm Höhe) werden verworfen."""
        gap = int(1.5 * mm) + 1
        best = np.zeros(strip.shape[0], np.int32)
        for k in range(min(gap, strip.shape[1])):
            run = np.cumprod(strip[:, k:], axis=1).sum(axis=1)
            best = np.maximum(best, np.where(run > 0, run + k, 0))
        return _median1d(best, max(3, int(4 * mm)) | 1).astype(np.int32)

    L = min(int(8 * mm), 250, w // 4)
    hb = h - bottom   # Zeilen des unten abgeschnittenen Hintergrunds nicht mitzählen
    left_runs = np.zeros(h, np.int32); right_runs = np.zeros(h, np.int32)
    edge_dark = g < 175   # Kantenschatten ist oft nur grau
    left_runs[:hb] = side_runs(edge_dark[:hb, :L])
    right_runs[:hb] = side_runs(edge_dark[:hb, w - L:][:, ::-1])
    left, right = int(left_runs[:hb].max(initial=0)), int(right_runs[:hb].max(initial=0))
    from .deskew import paper_color
    fill = paper_color(img)
    out = img.copy()
    pad = int(round(mm))   # 1 mm Sicherheitsabstand (Übergangszone Papier/Hintergrund)
    if top:
        out[: top + pad] = fill
    for r in np.nonzero(left_runs)[0]:
        out[r, : left_runs[r] + pad] = fill
    for r in np.nonzero(right_runs)[0]:
        out[r, w - right_runs[r] - pad:] = fill
    if bottom:
        out = out[: max(1, h - bottom - pad)]
        if info is not None:
            info["bottom_mm"] = (bottom + pad) / mm
    if not (bottom or top or left or right):
        return img
    log.info("Rand bereinigt: unten %.1f mm abgeschnitten, oben %.1f / links %.1f / rechts %.1f mm übermalt",
             bottom / mm, top / mm, left / mm, right / mm)
    return out


def _median1d(a: np.ndarray, k: int) -> np.ndarray:
    """Gleitender Median (ungerade Fensterbreite k) für kurze 1-D-Reihen."""
    r = k // 2
    p = np.pad(a, r, mode="edge")
    win = np.lib.stride_tricks.sliding_window_view(p, k)
    return np.median(win, axis=1)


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
