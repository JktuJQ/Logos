import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO, cast
from urllib.request import urlopen


from paths import BOOKS_DIR


def download_pdf(url: str, filename: str, expected_sha256: str | None = None) -> None:
    BOOKS_DIR.mkdir(parents=True, exist_ok=True)
    destination = BOOKS_DIR / filename
    with NamedTemporaryFile(dir=BOOKS_DIR, delete=False) as temporary:
        path = Path(temporary.name)
        try:
            with cast(BinaryIO, urlopen(url, timeout=30)) as response:
                while chunk := response.read(1024 * 1024):
                    _ = temporary.write(chunk)
            temporary.flush()
            with path.open("rb") as downloaded:
                if downloaded.read(5) != b"%PDF-":
                    raise ValueError(f"Expected a PDF from {url}")
                _ = downloaded.seek(0)
                if expected_sha256 is not None and (
                    hashlib.file_digest(downloaded, "sha256").hexdigest()
                    != expected_sha256
                ):
                    raise ValueError(f"Unexpected SHA-256 for {filename}")
            _ = path.replace(destination)
        finally:
            path.unlink(missing_ok=True)
    print(destination)
