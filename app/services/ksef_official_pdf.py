"""Wywołanie lokalnego, przypiętego generatora CIRFMF 1.1.48.

Proces Node czyta plik XML i zapisuje PDF na dysku. Treść nie idzie do logów
ani do usługi zewnętrznej.
"""

from __future__ import annotations

import logging
import os
import subprocess
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

OFFICIAL_GENERATOR_VERSION = "1.1.48"
OFFICIAL_GENERATOR_COMMIT = "1a54343d8cf3ab4532b344b5540458c97fbfaf01"
_MAX_PDF_BYTES = 30 * 1024 * 1024


class KSeFOfficialPdfError(RuntimeError):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def tool_dir() -> Path:
    override = os.environ.get("IFG_KSEF_PDF_TOOL_DIR")
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[2] / "tools" / "ksef-official-pdf"


def render_official_pdf(
    xml_bytes: bytes,
    *,
    ksef_number: str,
    qr_url: str | None,
    timeout_seconds: int = 30,
) -> tuple[bytes, str]:
    directory = tool_dir()
    script = directory / "render.mjs"
    bundle = directory / "vendor" / "ksef-fe-invoice-converter.js"
    if not script.is_file() or not bundle.is_file():
        raise KSeFOfficialPdfError("renderer_missing")
    node = os.environ.get("IFG_KSEF_PDF_NODE", "node")
    with tempfile.TemporaryDirectory(prefix="ksef-pdf-") as raw:
        work = Path(raw)
        os.chmod(work, 0o700)
        xml_path = work / "invoice.xml"
        pdf_path = work / "invoice.pdf"
        text_path = work / "invoice.txt"
        xml_path.write_bytes(xml_bytes)
        os.chmod(xml_path, 0o600)
        command = [
            node,
            str(script),
            "--xml",
            str(xml_path),
            "--pdf",
            str(pdf_path),
            "--text",
            str(text_path),
            "--nr",
            ksef_number,
        ]
        if qr_url:
            command.extend(["--qr", qr_url])
        try:
            completed = subprocess.run(
                command,
                cwd=directory,
                check=False,
                capture_output=True,
                timeout=timeout_seconds,
            )
        except subprocess.TimeoutExpired as exc:
            raise KSeFOfficialPdfError("renderer_timeout") from exc
        except OSError as exc:
            raise KSeFOfficialPdfError("renderer_missing") from exc
        if completed.returncode != 0:
            stderr = completed.stderr.decode("utf-8", errors="replace")
            if "Unknown XML Version" in stderr:
                raise KSeFOfficialPdfError("unsupported_schema")
            logger.info(
                "KSeF official pdf renderer failed code=%s", completed.returncode
            )
            raise KSeFOfficialPdfError("renderer")
        if not pdf_path.is_file() or not text_path.is_file():
            raise KSeFOfficialPdfError("renderer")
        pdf = pdf_path.read_bytes()
        if len(pdf) > _MAX_PDF_BYTES or not pdf.startswith(b"%PDF-"):
            raise KSeFOfficialPdfError("renderer")
        text = text_path.read_text(encoding="utf-8", errors="replace")
        return pdf, text
