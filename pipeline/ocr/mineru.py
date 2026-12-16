import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal, cast


def extract_pdf(
    pdf: Path,
    output: Path,
    *,
    mode: Literal["auto", "txt", "ocr"] = "auto",
    lang: str = "east_slavic",
    device: str | None = None,
    start: int = 0,
    end: int | None = None,
) -> Path:
    if pdf.suffix.lower() != ".pdf" or not pdf.is_file():
        raise ValueError(f"Expected an existing PDF: {pdf}")
    if output.suffix.lower() != ".json":
        raise ValueError(f"Expected a JSON output path: {output}")
    if start < 0 or (end is not None and end < start):
        raise ValueError("Expected 0 <= start <= end")
    executable = shutil.which("mineru")
    if executable is None:
        raise RuntimeError("MinerU not found. Run uv sync.")

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as workdir:
        command = [
            executable,
            "-p",
            str(pdf.resolve()),
            "-o",
            workdir,
            "-b",
            "pipeline",
            "-m",
            mode,
            "-l",
            lang,
            "-s",
            str(start),
        ]
        if end is not None:
            command.extend(("-e", str(end)))
        if device is not None:
            command.extend(("-d", device))
        _ = subprocess.run(command, check=True)

        results = list(Path(workdir).rglob("*_content_list.json"))
        if len(results) != 1:
            raise RuntimeError("Expected exactly one MinerU content list")
        result = results[0]
        document = cast(object, json.loads(result.read_text(encoding="utf-8")))
        if not isinstance(document, list) or not document:
            raise ValueError("MinerU produced an empty or invalid content list")
        middle = result.with_name(result.name.removesuffix("_content_list.json") + "_middle.json")
        if middle.is_file():
            from .page_breaks import repair_cross_page_text

            document = repair_cross_page_text(document, middle)
            result.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        _ = result.replace(output)
    return output
