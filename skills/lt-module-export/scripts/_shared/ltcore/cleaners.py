# Generated from shared/ltcore/cleaners.py by tools/sync_shared.py. Edit the source.
# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Output cleaners: the ``[[text_cleaners]]`` hooks and the built-in PDF metadata strip.

A cleaner is any external program the user configures (config ``text_cleaners``):
``name``, ``stage`` (fill-text, pdf or diagram), ``argv`` with the placeholders
{in} and {out} (fill-text, diagram) or {pdf} (pdf), and ``timeout_s`` (60). Each
runs on a temporary copy; the original is replaced atomically only when the
program exits 0 with a non-empty result (and, for PDFs, a file that still starts
with %PDF- and keeps its page count). A failure or timeout leaves it untouched.

The built-in strip (``pdf.strip_metadata``, on by default) removes the document
info dictionary, XMP and PieceInfo from every object and the Exif, XMP, IPTC and
comment segments of each JPEG whose decoded pixels stay equal (pikepdf and
Pillow), runs ``exiftool -all=`` when present, then rewrites the file without
/Info, catalog XMP or the old /ID and with a content-derived /ID (pikepdf, else a
qpdf 11.0 or newer JSON update), so the same draft always gives the same bytes.
It then reads every object again (pikepdf, else ``qpdf --json``) and reports
"cleaned" only when no Info dictionary, XMP stream (at document or page level) or
PieceInfo is left. When neither tool can do that check, or page text, image
pixels, link targets or the page count differ afterwards, the result is "failed"
and the original is kept.

API: ``cleaners_for(stage, cfg)`` (entries in config order); ``run_cleaner(entry,
path)`` (temporary copies, atomic replace, never raises: a Result with status
cleaned, unchanged, failed or timeout); ``run_one(entry, {"in", "out", "pdf"},
timeout_s)`` (runs on the caller's files, raises CleanerError); ``run_stage``;
``finalize(paths, stage=)`` (cleaners, then the strip for stage pdf);
``strip_pdf_metadata(path)`` -> Result; ``strip_pdf(path)`` -> dict with status
cleaned, already-clean or error.

    python3 -m ltcore.cleaners run --stage pdf [--config F] [--no-strip] FILE...
    python3 -m ltcore.cleaners strip FILE.pdf...
    python3 -m ltcore.cleaners list [--config F]

Exit codes: 0 when no result failed or timed out, 1 otherwise.
"""
from __future__ import annotations

import sys
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import argparse
import hashlib
import importlib
import io
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field

from ltcore import config

NEEDS: list[str] = []
STAGES = ("fill-text", "pdf", "diagram")
STRUCTURAL = {
    # Tool version identifies the metadata reader.
    "ExifTool:ExifToolVersion",
    # PDF tags describe structure, accessibility, forms and initial viewing settings.
    "PDF:PDFVersion", "PDF:Linearized", "PDF:PageCount", "PDF:PageMode",
    "PDF:Language", "PDF:TaggedPDF", "PDF:PageLayout", "PDF:HasXFA",
    # PNG tags describe image encoding, colour rendering and physical dimensions.
    "PNG:ImageWidth", "PNG:ImageHeight", "PNG:BitDepth", "PNG:ColorType",
    "PNG:Compression", "PNG:Filter", "PNG:Interlace", "PNG:SRGBRendering",
    "PNG:Gamma", "PNG:BackgroundColor", "PNG:PixelsPerUnitX",
    "PNG:PixelsPerUnitY", "PNG:PixelUnits",
    # Composite tags describe dimensions derived from structural values.
    "Composite:ImageSize", "Composite:Megapixels",
}


class CleanerError(Exception):
    """A cleaner definition, execution or PDF validation failed."""


@dataclass
class Result:
    """One cleaner run on one file. Fields read as attributes or as keys
    (``r.status`` or ``r["status"]``); ``as_dict()`` gives a plain dict."""
    name: str
    stage: str
    path: str
    status: str  # "cleaned" | "unchanged" | "failed" | "timeout" | "skipped" | "ran"
    detail: str = ""
    argv: list[str] = field(default_factory=list)
    returncode: int | None = None

    def as_dict(self) -> dict:
        return {"name": self.name, "stage": self.stage, "path": self.path, "file": self.path,
                "status": self.status, "detail": self.detail, "argv": list(self.argv),
                "returncode": self.returncode}

    def __getitem__(self, key: str):
        return self.as_dict()[key]

    def get(self, key: str, default=None):
        return self.as_dict().get(key, default)

    def keys(self):
        return self.as_dict().keys()

    @property
    def ok(self) -> bool:
        return self.status in ("cleaned", "unchanged", "ran")


def _tempdir(prefix: str):
    import tempfile
    return tempfile.TemporaryDirectory(prefix=prefix)


def _optional(name):
    try:
        return importlib.import_module(name)
    except ImportError:
        return None


def cleaners_for(stage: str, cfg=None, entries: list[dict] | None = None) -> list[dict]:
    """Return independent entry dictionaries in configuration order."""
    if stage not in STAGES:
        raise CleanerError(f"unknown cleaner stage: {stage}")
    if entries is None:
        cfg = config.load() if cfg is None else cfg
        entries = cfg.get("text_cleaners", [])
    selected = []
    for entry in entries:
        if entry.get("stage") == stage:
            item = dict(entry)
            item["argv"] = list(entry["argv"])
            item.setdefault("timeout_s", 60)
            selected.append(item)
    return selected


def build_argv(entry: dict, *, src: str | None = None, dst: str | None = None,
               pdf: str | None = None) -> list[str]:
    """Expand only the three supported literal placeholders."""
    stage = entry.get("stage")
    if stage not in STAGES:
        raise CleanerError(f"unknown cleaner stage: {stage}")
    values = {"in": src, "out": dst, "pdf": pdf}
    required = ("pdf",) if stage == "pdf" else ("in", "out")
    for name in required:
        if values[name] is None:
            raise CleanerError(f"{stage} cleaner needs a value for {{{name}}}")
    argv = entry.get("argv")
    if not isinstance(argv, list) or not argv or any(not isinstance(a, str) for a in argv):
        raise CleanerError("cleaner argv must be a non-empty list of strings")

    def expand(match):
        name = match.group(1)
        if values[name] is None:
            raise CleanerError(f"missing value for {{{name}}}")
        return str(values[name])

    return [re.sub(r"\{(in|out|pdf)\}", expand, arg) for arg in argv]


def _replace(path: Path, data: bytes):
    """Replace through a closed temporary file on the destination filesystem."""
    import tempfile
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".lt-clean-", delete=False) as f:
            temporary = Path(f.name)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        shutil.copymode(path, temporary)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _page_count(data: bytes) -> int | None:
    """Pages in a PDF, read with pikepdf, else ``qpdf --show-npages``. None when
    neither is installed. Raises CleanerError when the tool cannot read the file."""
    pikepdf = _optional("pikepdf")
    if pikepdf is not None:
        try:
            with pikepdf.open(io.BytesIO(data)) as pdf:
                return len(pdf.pages)
        except Exception as exc:
            raise CleanerError(f"could not validate PDF page counts: {exc}") from exc
    executable = shutil.which("qpdf")
    if executable is None:
        return None
    try:
        with _tempdir("lt-pages-") as directory:
            path = Path(directory) / "document.pdf"
            path.write_bytes(data)
            completed = subprocess.run([executable, "--show-npages", str(path)],
                                       capture_output=True, text=True, timeout=60, encoding="utf-8")
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CleanerError(f"could not validate PDF page counts: {exc}") from exc
    count = completed.stdout.strip()
    # qpdf exits 3 when it repaired the file with warnings; the count still holds.
    if completed.returncode not in (0, 3) or not count.isdigit():
        raise CleanerError(f"could not validate PDF page counts: qpdf exit "
                           f"{completed.returncode}: {completed.stderr.strip()}")
    return int(count)


def _check_pdf(before: bytes, after: bytes) -> str:
    if not after.startswith(b"%PDF-"):
        raise CleanerError("cleaner output does not start with %PDF-")
    pages = _page_count(before)
    if pages is None:
        return "page count not checked (needs pikepdf or qpdf)"
    if _page_count(after) != pages:
        raise CleanerError("PDF page count changed")
    return ""


def run_cleaner(entry: dict, path: str | os.PathLike, *, timeout_s: int | None = None,
                runner=subprocess.run) -> Result:
    """Run against temporary copies and install successful output atomically."""
    path = Path(path)
    stage = entry.get("stage", "")
    result = Result(entry.get("name", "unnamed"), stage, str(path), "failed")
    try:
        timeout = entry.get("timeout_s", 60) if timeout_s is None else timeout_s
        if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
            raise CleanerError("timeout_s must be a positive integer")
        original = path.read_bytes()
        with _tempdir("lt-clean-") as directory:
            src = Path(directory) / f"in{path.suffix}"
            dst = Path(directory) / f"out{path.suffix}"
            src.write_bytes(original)
            result.argv = build_argv(entry, src=str(src), dst=str(dst), pdf=str(src))
            try:
                completed = runner(result.argv, capture_output=True, text=True, timeout=timeout,
                                   encoding="utf-8", errors="replace")
            except FileNotFoundError:
                result.detail = f"executable not found: {result.argv[0]}"
                return result
            result.returncode = completed.returncode
            if completed.returncode != 0:
                message = (getattr(completed, "stderr", "") or
                           getattr(completed, "stdout", "") or "").strip()
                result.detail = f"exit {completed.returncode}" + (f": {message}" if message else "")
                return result
            output = src if stage == "pdf" else dst
            if not output.is_file() or output.stat().st_size == 0:
                result.detail = "cleaner produced no non-empty output file"
                return result
            cleaned = output.read_bytes()
            if stage == "pdf":
                result.detail = _check_pdf(original, cleaned)
            if cleaned == original:
                result.status = "unchanged"
            else:
                _replace(path, cleaned)
                result.status = "cleaned"
    except subprocess.TimeoutExpired:
        result.status, result.detail = "timeout", f"exceeded {timeout} seconds"
    except (OSError, CleanerError) as exc:
        result.detail = str(exc)
    return result


def run_one(entry: dict, placeholders: dict, timeout_s: int | None = None, *,
            runner=subprocess.run) -> Result:
    """Run one cleaner on the caller's own files: ``placeholders`` maps "in", "out"
    and "pdf" to paths; the argv list runs with no shell. Raises CleanerError on a bad
    entry, a missing program, a non-zero exit, a timeout, an ``{out}`` file that is
    missing or empty, or a ``{pdf}`` file that no longer starts with %PDF-. The
    caller keeps its own copy for a rollback; ``run_cleaner`` does that itself."""
    name = entry.get("name", "unnamed")
    timeout = entry.get("timeout_s", 60) if timeout_s is None else timeout_s
    if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
        raise CleanerError(f"cleaner {name!r}: timeout_s must be a positive integer")
    values = {k: (None if placeholders.get(k) is None else str(placeholders[k])) for k in ("in", "out", "pdf")}
    argv = build_argv(entry, src=values["in"], dst=values["out"], pdf=values["pdf"])
    used = {m for a in entry["argv"] for m in re.findall(r"\{(in|out|pdf)\}", a)}
    result = Result(name, entry.get("stage", ""), values["pdf"] or values["in"] or "", "ran", argv=argv)
    try:
        completed = runner(argv, capture_output=True, text=True, timeout=timeout,
                           encoding="utf-8", errors="replace")
    except FileNotFoundError:
        raise CleanerError(f"cleaner {name!r}: executable not found: {argv[0]}") from None
    except subprocess.TimeoutExpired:
        raise CleanerError(f"cleaner {name!r} did not finish within {timeout} s") from None
    result.returncode = completed.returncode
    if completed.returncode != 0:
        message = (getattr(completed, "stderr", "") or getattr(completed, "stdout", "") or "").strip()
        raise CleanerError(f"cleaner {name!r} exited {completed.returncode}"
                           + (f": {message[-300:]}" if message else ""))
    if "out" in used:
        out = Path(values["out"])
        if not out.is_file() or out.stat().st_size == 0:
            raise CleanerError(f"cleaner {name!r} wrote no non-empty {{out}} file ({out})")
    if "pdf" in used:
        with open(values["pdf"], "rb") as fh:
            if not fh.read(5).startswith(b"%PDF-"):
                raise CleanerError(f"cleaner {name!r} left {values['pdf']} not starting with %PDF-")
    return result


def run_stage(stage: str, paths, *, cfg=None, entries=None, runner=subprocess.run) -> list[Result]:
    """Run each configured cleaner over all paths, preserving both orders."""
    selected = cleaners_for(stage, cfg=cfg, entries=entries)
    files = list(paths)
    return [run_cleaner(entry, path, runner=runner) for entry in selected for path in files]


def _jpeg_without_metadata(data: bytes):
    """Cut metadata segments while preserving JPEG scan data and colour transforms."""
    if data[:2] != b"\xff\xd8":
        return None
    out, pos, cut = bytearray(data[:2]), 2, False
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            return None
        marker = data[pos + 1]
        if marker == 0xFF:
            out.append(0xFF)
            pos += 1
            continue
        if marker == 0x01 or 0xD0 <= marker <= 0xD9:
            return None
        if marker == 0xDA:
            return bytes(out + data[pos:]) if cut else None
        length = int.from_bytes(data[pos + 2:pos + 4], "big")
        end = pos + 2 + length
        if length < 2 or end > len(data):
            return None
        body = data[pos + 4:end]
        keep = (not (0xE0 <= marker <= 0xEF or marker == 0xFE) or marker == 0xE0
                or (marker == 0xE2 and body.startswith(b"ICC_PROFILE\0"))
                or (marker == 0xEE and body.startswith(b"Adobe")))
        if keep:
            out.extend(data[pos:end])
        else:
            cut = True
        pos = end
    return None


def strip_pdf_bytes(data: bytes) -> tuple[bytes, int]:
    """(bytes, JPEG images cut): the PDF without /Info, XMP (/Metadata) and /PieceInfo on
    any object, and without Exif, XMP, IPTC and comment segments in JPEGs whose
    decoded pixels stay equal. Needs pikepdf and Pillow."""
    pikepdf, image = _optional("pikepdf"), _optional("PIL.Image")
    if pikepdf is None or image is None:
        raise CleanerError("strip_pdf_bytes needs pikepdf and Pillow")

    def decoded(raw):
        with image.open(io.BytesIO(raw)) as im:
            return im.mode, im.size, im.tobytes()

    cut = dropped = 0
    with pikepdf.open(io.BytesIO(data)) as pdf:
        if "/Info" in pdf.trailer:
            del pdf.trailer["/Info"]
            dropped += 1
        for obj in pdf.objects:
            if not isinstance(obj, (pikepdf.Dictionary, pikepdf.Stream)):
                continue
            for key in ("/Info", "/Metadata", "/PieceInfo"):
                if key in obj:
                    del obj[key]
                    dropped += 1
            if not isinstance(obj, pikepdf.Stream) or obj.get("/Subtype") != "/Image":
                continue
            filt = obj.get("/Filter")
            if (list(filt) if isinstance(filt, pikepdf.Array) else [filt]) != [pikepdf.Name.DCTDecode]:
                continue
            raw = obj.read_raw_bytes()
            new = _jpeg_without_metadata(raw)
            if new is not None:
                try:
                    same = decoded(raw) == decoded(new)
                except OSError:
                    same = False
                if same:
                    obj.write(new, filter=filt, decode_parms=obj.get("/DecodeParms"))
                    cut += 1
        if not (cut or dropped):
            return data, 0
        output = io.BytesIO()
        pdf.save(output)
        return output.getvalue(), cut


def _qpdf_json(executable: str, path: Path, *, warnings_ok: bool = False) -> list:
    """[header, objects] from ``qpdf --json --json-key=qpdf`` (JSON v2, qpdf 11.0 or
    newer): objects maps "trailer" and "obj:N G R" to their values, without stream
    data. Reals load as Decimal so ``_json_text`` writes their digits unchanged.
    Raises CleanerError on a qpdf failure or an incomplete document."""
    # qpdf writes UTF-8. Text mode alone decodes with the locale code page (cp1252 on
    # Windows), which fails on some bytes and turns others into different characters.
    completed = subprocess.run([executable, "--json", "--json-key=qpdf", str(path)],
                               capture_output=True, encoding="utf-8", timeout=60)
    # qpdf exits 3 when it repaired the file with warnings; the JSON is still complete.
    if completed.returncode not in ((0, 3) if warnings_ok else (0,)):
        raise CleanerError(f"qpdf --json exit {completed.returncode}: {completed.stderr.strip()}")
    try:
        import decimal
        doc = json.loads(completed.stdout, parse_float=decimal.Decimal)
        objects = doc["qpdf"]
        complete = (doc["version"] == 2 and len(objects) == 2
                    and isinstance(objects[1], dict) and "trailer" in objects[1])
    except (ValueError, KeyError, TypeError) as exc:
        raise CleanerError(f"qpdf --json output unreadable: {exc}") from exc
    if not complete:
        raise CleanerError("qpdf --json output is not a complete JSON v2 document")
    return objects


def _json_text(value) -> str:
    """JSON text in which Decimal values keep the exact digits qpdf wrote."""
    import decimal
    if isinstance(value, decimal.Decimal):
        return format(value, "f")
    if isinstance(value, dict):
        return "{" + ",".join(f"{json.dumps(key)}:{_json_text(item)}"
                              for key, item in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ",".join(_json_text(item) for item in value) + "]"
    return json.dumps(value)


def _qpdf_rewrite(executable: str, data: bytes) -> bytes:
    """One qpdf pass: linearized, without /Info, the old /ID or catalog XMP."""
    with _tempdir("lt-pdf-") as directory:
        src, dst = Path(directory) / "in.pdf", Path(directory) / "out.pdf"
        update = Path(directory) / "update.json"
        src.write_bytes(data)
        # --remove-info and --remove-metadata arrived in qpdf 11.10, and --remove-info
        # keeps /ModDate and the first /ID string. A JSON v2 update (qpdf 11.0 and newer)
        # replaces the trailer without /Info and /ID, so qpdf derives both /ID strings
        # from the content, as the pikepdf branch of qpdf_settle does.
        header, objects = _qpdf_json(executable, src, warnings_ok=True)
        trailer = objects["trailer"].get("value")
        root = trailer.get("/Root") if isinstance(trailer, dict) else None
        catalog = objects.get(f"obj:{root}", {}).get("value") if isinstance(root, str) else None
        if not isinstance(catalog, dict):
            raise CleanerError("qpdf --json shows no trailer /Root catalog dictionary")
        changes = {"trailer": {"value": {key: item for key, item in trailer.items()
                                         if key not in ("/ID", "/Info")}}}
        xmp = catalog.get("/Metadata")
        stream = objects.get(f"obj:{xmp}", {}).get("stream") if isinstance(xmp, str) else None
        if isinstance(stream, dict) and stream.get("dict", {}).get("/Type") == "/Metadata":
            # qpdf writes no key whose value is a null object, so a null XMP stream drops
            # the catalog's /Metadata and leaves its other bytes alone. A catalog written
            # back from JSON stores UTF-16 strings that fit PDFDocEncoding as
            # PDFDocEncoding, which changes name tree keys.
            changes[f"obj:{xmp}"] = {"value": None}
        elif xmp is not None:
            changes[f"obj:{root}"] = {"value": {key: item for key, item in catalog.items()
                                                if key != "/Metadata"}}
        update.write_text(_json_text({"qpdf": [header, changes]}), encoding="utf-8", newline="\n")
        completed = subprocess.run(
            [executable, str(src), f"--update-from-json={update}", "--linearize",
             "--deterministic-id", str(dst)],
            capture_output=True, text=True, timeout=60, encoding="utf-8")
        if completed.returncode not in (0, 3):
            raise CleanerError(f"qpdf failed: {completed.stderr.strip()}")
        return dst.read_bytes()


def qpdf_settle(data: bytes) -> bytes:
    """Rewrite metadata edits and use a content-derived document identifier."""
    pikepdf = _optional("pikepdf")
    if pikepdf is not None:
        with pikepdf.open(io.BytesIO(data)) as pdf:
            for key in ("/ID", "/Info"):
                if key in pdf.trailer:
                    del pdf.trailer[key]
            if "/Metadata" in pdf.Root:
                del pdf.Root["/Metadata"]
            output = io.BytesIO()
            pdf.save(output, linearize=True, deterministic_id=True)
            return output.getvalue()
    executable = shutil.which("qpdf")
    if executable is None:
        raise CleanerError("PDF rewrite needs pikepdf or qpdf")
    # qpdf (11.9 and 12.4 alike) writes /Filter after /Length in a stream it has just
    # compressed and sorts the keys when it reads the file back, so a second pass
    # changes the bytes once more. Rewriting until a pass changes nothing keeps a
    # cleaned file unchanged by the next strip.
    for _ in range(3):
        settled = _qpdf_rewrite(executable, data)
        if settled == data:
            break
        data = settled
    return data


def pdf_content(data: bytes):
    """Capture available page text, image pixels and link destinations."""
    pikepdf = _optional("pikepdf")
    mupdf = _optional("pymupdf") or _optional("fitz")
    image = _optional("PIL.Image")
    content = {}
    if mupdf is not None:
        with mupdf.open(stream=data, filetype="pdf") as document:
            content["page text"] = [page.get_text("text") for page in document]
            content["page count"] = len(document)
    if pikepdf is not None:
        with pikepdf.open(io.BytesIO(data)) as pdf:
            content["page count"] = len(pdf.pages)
            page_ids = {page.obj.objgen: index for index, page in enumerate(pdf.pages)}

            def value(item):
                reference = getattr(item, "objgen", (0, 0))
                if reference in page_ids:
                    return ("page", page_ids[reference])
                if isinstance(item, pikepdf.Array):
                    return [value(part) for part in item]
                if isinstance(item, pikepdf.Dictionary):
                    return [(str(key), value(item[key])) for key in sorted(item.keys())]
                return None if item is None else str(item)

            links, images = [], []
            for page in pdf.pages:
                links.append([
                    (value(annotation.get("/Dest")), value(annotation.get("/A")))
                    for annotation in (page.obj.get("/Annots") or [])
                    if isinstance(annotation, pikepdf.Dictionary)
                    and annotation.get("/Subtype") == "/Link"
                ])
                if image is not None:
                    found = page.get_images() if hasattr(page, "get_images") else page.images
                    pixels = []
                    for name, obj in sorted(found.items(), key=lambda pair: str(pair[0])):
                        with pikepdf.PdfImage(obj).as_pil_image() as im:
                            pixels.append((str(name), im.mode, im.size,
                                           hashlib.sha256(im.tobytes()).hexdigest()))
                    images.append(pixels)
            content["link targets"] = links
            if image is not None:
                content["image pixels"] = images
    return content or None


def residual_metadata(path) -> list[str] | None:
    """List nonstructural metadata tags; preserve ICC colour profile tags."""
    executable = shutil.which("exiftool")
    if executable is None:
        return None
    try:
        completed = subprocess.run(
            [executable, "-j", "-a", "-G1", "-n", str(path)],
            capture_output=True, text=True, timeout=60, encoding="utf-8")
        tags = json.loads(completed.stdout)[0]
        if completed.returncode != 0 or not isinstance(tags, dict):
            return None
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError, KeyError, TypeError):
        return None
    return sorted(key for key in tags if ":" in key and key not in STRUCTURAL
                  and not key.startswith(("System:", "File:", "ICC")))


def metadata_left(data: bytes) -> list[str] | None:
    """Inspect every PDF object for Info, XMP and PieceInfo metadata.
    Return None when neither pikepdf nor a complete qpdf JSON inspection works."""
    pikepdf = _optional("pikepdf")
    if pikepdf is None:
        executable = shutil.which("qpdf")
        if executable is None:
            return None
        try:
            with _tempdir("lt-meta-check-") as directory:
                path = Path(directory) / "document.pdf"
                path.write_bytes(data)
                objects = _qpdf_json(executable, path)
            left = []

            def inspect(value):
                if isinstance(value, dict):
                    for key, child in value.items():
                        if key == "/Info":
                            left.append("Info")
                        elif key == "/Metadata" or (key == "/Type" and child == "/Metadata"):
                            left.append("XMP")
                        elif key == "/PieceInfo":
                            left.append("PieceInfo")
                        inspect(child)
                elif isinstance(value, list):
                    for child in value:
                        inspect(child)

            inspect(objects[1])
            return sorted(set(left))
        except (OSError, subprocess.TimeoutExpired, CleanerError, ValueError, KeyError, TypeError):
            return None
    left = []
    with pikepdf.open(io.BytesIO(data)) as pdf:
        if "/Info" in pdf.trailer:
            left.append("Info")
        n = sum(1 for obj in pdf.objects
                if isinstance(obj, (pikepdf.Dictionary, pikepdf.Stream)) and "/Metadata" in obj)
        if n:
            left.append(f"XMP on {n} objects")
        if any(isinstance(obj, (pikepdf.Dictionary, pikepdf.Stream)) and
               "/PieceInfo" in obj for obj in pdf.objects):
            left.append("PieceInfo")
    return left


def strip_pdf_metadata(path) -> Result:
    """Strip a PDF's metadata in place: no /Info, no XMP packet, a content-derived /ID.
    Steps: pikepdf object and JPEG strip, ``exiftool -all=``, then a rewrite with
    pikepdf (else qpdf 11.0 or newer), so exiftool's incremental update leaves no old
    revision.
    The file is replaced atomically, and only when page text, image pixels and link
    targets are unchanged. Returns a Result with status cleaned, unchanged, failed,
    or timeout. Missing metadata validation tools produce a failed result."""
    path = Path(path)
    result = Result("builtin-metadata", "pdf", str(path), "failed")
    steps = []
    pikepdf, image = _optional("pikepdf"), _optional("PIL.Image")
    exiftool, qpdf = shutil.which("exiftool"), shutil.which("qpdf")
    if pikepdf is None and qpdf is None:
        result.detail = "complete PDF metadata validation unavailable (needs pikepdf or qpdf); original kept"
        return result
    try:
        original = path.read_bytes()
        before = pdf_content(original)
        cleaned = original
        if pikepdf is not None and image is not None:
            cleaned, count = strip_pdf_bytes(cleaned)
            steps.append(f"object metadata stripped; {count} JPEG images stripped")
        else:
            steps.append("object/JPEG metadata strip skipped (needs pikepdf and Pillow)")
        if exiftool is not None:
            with _tempdir("lt-meta-") as directory:
                temporary = Path(directory) / "document.pdf"
                temporary.write_bytes(cleaned)
                completed = subprocess.run(
                    [exiftool, "-all=", "-overwrite_original", str(temporary)],
                    capture_output=True, text=True, timeout=60, encoding="utf-8")
                if completed.returncode != 0:
                    raise CleanerError(f"exiftool failed: {completed.stderr.strip()}")
                cleaned = temporary.read_bytes()
            steps.append("exiftool metadata stripped")
        else:
            steps.append("exiftool skipped (needs exiftool)")
        cleaned = qpdf_settle(cleaned)
        steps.append(f"deterministic rewrite with {'pikepdf' if pikepdf is not None else 'qpdf'}")
        note = _check_pdf(original, cleaned)
        if note:
            steps.append(note)
        left = metadata_left(cleaned)
        if left is None:
            raise CleanerError("complete PDF metadata validation unavailable; original kept")
        if left:
            raise CleanerError(f"metadata left after the rewrite: {', '.join(left)}; original kept")
        after = pdf_content(cleaned)
        if before != after:
            keys = set(before or {}) | set(after or {})
            changed = sorted(key for key in keys if (before or {}).get(key) != (after or {}).get(key))
            raise CleanerError(f"PDF content changed: {', '.join(changed)}; original kept")
        for key, dependency in (("page text", "PyMuPDF"),
                                ("image pixels", "pikepdf and Pillow"),
                                ("link targets", "pikepdf")):
            if key not in (before or {}):
                steps.append(f"{key} comparison skipped (needs {dependency})")
        if cleaned != original:
            _replace(path, cleaned)
            result.status = "cleaned"
        else:
            result.status = "unchanged"
    except subprocess.TimeoutExpired as exc:
        result.status = "timeout"
        steps.append(f"PDF metadata step exceeded {exc.timeout} seconds")
    except Exception as exc:
        steps.append(f"{type(exc).__name__}: {exc}")
    result.detail = "; ".join(steps)
    return result


STRIP_STATUS = {"cleaned": "cleaned", "unchanged": "already-clean"}


def strip_pdf(path) -> dict:
    """``strip_pdf_metadata`` as a dict: {"file", "status", "detail"} with status
    "cleaned", "already-clean" or "error" (failed, timeout or no tool to do it)."""
    r = strip_pdf_metadata(path)
    return {"file": r.path, "status": STRIP_STATUS.get(r.status, "error"), "detail": r.detail,
            "result": r.status}


def finalize(paths, *, stage: str, cfg=None, entries=None, runner=subprocess.run,
             strip_metadata: bool | None = None) -> list[Result]:
    """Run configured cleaners, then optional built-in PDF metadata stripping."""
    files = list(paths)
    results = run_stage(stage, files, cfg=cfg, entries=entries, runner=runner)
    if stage == "pdf":
        if strip_metadata is None:
            cfg = config.load() if cfg is None else cfg
            strip_metadata = cfg.get("pdf.strip_metadata", True)
        if strip_metadata:
            results.extend(strip_pdf_metadata(path) for path in files
                           if Path(path).suffix.lower() == ".pdf")
    return results


def main(argv=None) -> int:
    from ltcore.streams import configure_utf8
    configure_utf8()

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("--stage", required=True, choices=STAGES)
    run.add_argument("--config")
    run.add_argument("--no-strip", action="store_true")
    run.add_argument("paths", nargs="+")
    listing = commands.add_parser("list")
    listing.add_argument("--config")
    strip = commands.add_parser("strip")
    strip.add_argument("paths", nargs="+")
    args = parser.parse_args(argv)
    try:
        if args.command == "strip":
            results = [strip_pdf_metadata(path) for path in args.paths]
        else:
            cfg = config.load(args.config)
            if args.command == "list":
                for entry in cfg.get("text_cleaners", []):
                    print(json.dumps(entry))
                return 0
            results = finalize(args.paths, stage=args.stage, cfg=cfg,
                               strip_metadata=False if args.no_strip else None)
        for result in results:
            detail = " ".join(result.detail.split())
            print(f"{result.status} {result.name} {result.path}  {detail}")
        return int(any(result.status in ("failed", "timeout") for result in results))
    except (config.ConfigError, CleanerError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
