"""Turn a file or a URL into plain text.

Text out of TXT/MD/HTML/PDF/EPUB/DOCX/RTF. Pages and images without a text layer
go through on-device OCR (`opsis.ocr`) — no models, no GPU, no downloads.
Everything here is pure Python except the OCR call.
"""
from __future__ import annotations

import io
import ipaddress
import re
import socket
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from . import ocr

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".heic", ".heif"}
TEXT_SUFFIXES = {".txt", ".md", ".markdown"}
HTML_SUFFIXES = {".html", ".htm"}
SUPPORTED = TEXT_SUFFIXES | HTML_SUFFIXES | IMAGE_SUFFIXES | {".pdf", ".epub", ".docx", ".rtf"}

# A page with fewer characters than this is treated as a scan and sent to OCR.
MIN_CHARS_PER_PAGE = 40
MAX_DOWNLOAD = 20 * 1024 * 1024
MAX_REDIRECTS = 5
# An EPUB is a zip: 64 MB on disk can inflate to gigabytes. Sizes come from the
# central directory and are checked before anything is inflated, and each read is
# bounded so a member that lies about its size cannot get past the cap either.
EPUB_MEMBER_MAX = 32 * 1024 * 1024
EPUB_TOTAL_MAX = 256 * 1024 * 1024


class ExtractError(Exception):
    """The source could not be turned into text."""


class NeedsOcr(ExtractError):
    """The source has no text layer and no OCR backend is available."""


# ---------------------------------------------------------------- helpers

def _tidy(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


GUTENBERG_START = re.compile(
    r"^[ \t]*\*{3}[ \t]*START OF (?:THE|THIS) PROJECT GUTENBERG E-?BOOK\b[^*]{0,300}\*{3}[ \t]*$",
    re.I | re.M)
GUTENBERG_END = re.compile(
    r"^[ \t]*\*{3}[ \t]*END OF (?:THE|THIS) PROJECT GUTENBERG E-?BOOK\b", re.I | re.M)
GUTENBERG_END_LINE = re.compile(
    r"^[ \t]*End of (?:the )?Project Gutenberg(?:'s)? (?:E-?book|E-?text)\b.*$", re.I | re.M)


def strip_gutenberg(text: str) -> str:
    """The book without Project Gutenberg's header, licence and footer.

    Only text between the `*** START OF ... ***` and `*** END OF ...` markers is the
    book; everything outside them is boilerplate that would otherwise become the first
    and last parts of the film. Text without the markers comes back unchanged.
    """
    start = GUTENBERG_START.search(text)
    if start is None:
        return text
    body = text[start.end():]
    end = GUTENBERG_END.search(body)
    if end is not None:
        body = body[:end.start()]
    tail = list(GUTENBERG_END_LINE.finditer(body))
    if tail and not body[tail[-1].end():].strip():
        body = body[:tail[-1].start()]
    return body.strip()


def _paragraphs(text: str) -> str:
    """Rejoin wrapped lines, keeping blank-line paragraph breaks."""
    blocks = re.split(r"\n\s*\n", text)
    cleaned = []
    for block in blocks:
        joined = re.sub(r"\s*\n\s*", " ", block).strip()
        if joined:
            cleaned.append(joined)
    return "\n\n".join(cleaned)


def _read_text_file(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _html_to_text(markup: str) -> str:
    try:
        import trafilatura

        extracted = trafilatura.extract(markup, include_comments=False,
                                        include_tables=False, favor_recall=True)
        if extracted and extracted.strip():
            return _tidy(extracted)
    except Exception:
        pass
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(markup, "html.parser")
    for tag in soup(["script", "style", "nav", "footer"]):
        tag.decompose()
    return _tidy(soup.get_text("\n"))


def _pdf_pages_to_text(path: Path) -> str:
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(str(path))
    chunks: list[str] = []
    try:
        for index in range(len(document)):
            page = document[index]
            try:
                text = page.get_textpage().get_text_range() or ""
            except Exception:
                text = ""
            if len(text.strip()) < MIN_CHARS_PER_PAGE:
                # A short text layer may be a title page or a stray page number on a
                # scan: ask OCR, and keep whichever reading has more text. With no OCR
                # backend, keep whatever the text layer gave us unless it is empty.
                if ocr.available():
                    ocr_text = _ocr_pdf_page(page, index) or ""
                    if len(ocr_text.strip()) > len(text.strip()):
                        text = ocr_text
                elif len(text.strip()) < 3:
                    raise NeedsOcr(
                        "This PDF page has no text layer and no OCR backend is installed "
                        "(Windows.Media.Ocr language pack needed)."
                    )
            if text.strip():
                chunks.append(_paragraphs(text))
            page.close()
    finally:
        document.close()
    return _tidy("\n\n".join(chunks))


def _ocr_pdf_page(page, index: int) -> str:
    if not ocr.available():
        raise NeedsOcr(
            "This PDF page has no text layer and no OCR backend is installed "
            "(Windows.Media.Ocr language pack needed)."
        )
    try:
        image = page.render(scale=2.0).to_pil()
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return ocr.recognize_bytes(buffer.getvalue())
    except NeedsOcr:
        raise
    except Exception as exc:  # noqa: BLE001
        raise NeedsOcr(f"OCR failed on page {index + 1}: {exc}") from exc


def _read_member(archive: zipfile.ZipFile, name: str, budget: list[int]) -> bytes:
    """One member, refused if it (or the running total) is too large to inflate."""
    info = archive.getinfo(name)
    if info.file_size > EPUB_MEMBER_MAX or info.file_size > budget[0]:
        raise ExtractError("this EPUB inflates to more than Opsis will read")
    with archive.open(info) as handle:
        data = handle.read(min(EPUB_MEMBER_MAX, budget[0]) + 1)
    if len(data) > min(EPUB_MEMBER_MAX, budget[0]):
        raise ExtractError("this EPUB inflates to more than Opsis will read")
    budget[0] -= len(data)
    return data


def _epub_member(base: str, href: str, names: set[str]) -> str | None:
    """The zip name a manifest href points at.

    Hrefs are URLs relative to the OPF: `Text/ch%201.xhtml` and `../OEBPS/x.xhtml`
    are both valid and both name files that a literal lookup misses.
    """
    import posixpath
    from urllib.parse import unquote

    decoded = unquote(href)
    for candidate in (posixpath.normpath(posixpath.join(base, decoded)),
                      decoded, base + href, href):
        if candidate in names:
            return candidate
    return None


def _epub_to_text(path: Path) -> str:
    from bs4 import BeautifulSoup

    budget = [EPUB_TOTAL_MAX]
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        container = next((n for n in names if n.lower().endswith("container.xml")), None)
        if not container:
            raise ExtractError("EPUB has no META-INF/container.xml")
        container_xml = _read_member(archive, container, budget).decode("utf-8", errors="replace")
        soup = BeautifulSoup(container_xml, "xml")
        rootfile = soup.find("rootfile")
        if rootfile is None or not rootfile.get("full-path"):
            raise ExtractError("EPUB container names no rootfile")

        opf = rootfile["full-path"]
        base = opf.rsplit("/", 1)[0] + "/" if "/" in opf else ""
        opf_soup = BeautifulSoup(_read_member(archive, opf, budget).decode("utf-8", errors="replace"), "xml")

        manifest = {}
        for item in opf_soup.find_all("item"):
            item_id = item.get("id")
            href = item.get("href")
            if item_id and href:
                manifest[item_id] = href.split("#")[0]

        order = [manifest.get(ref.get("idref"))
                 for ref in opf_soup.find_all("itemref")]
        order = [href for href in order if href]
        if not order:  # no spine: fall back to manifest order
            order = list(manifest.values())

        chunks = []
        for href in order:
            member = _epub_member(base, href, names)
            if member is None:
                continue
            markup = _read_member(archive, member, budget).decode("utf-8", errors="replace")
            page = BeautifulSoup(markup, "html.parser")
            for tag in page(["script", "style"]):
                tag.decompose()
            text = _tidy(page.get_text("\n"))
            if text:
                chunks.append(text)
    return _tidy("\n\n".join(chunks))


def _docx_to_text(path: Path) -> str:
    import docx

    document = docx.Document(str(path))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append("\t".join(cell.text for cell in row.cells))
    return _tidy("\n".join(parts))


_RTF_SPECIAL = {"par": "\n", "line": "\n", "tab": "\t"}


# Groups whose text is never part of the document: font, colour and style tables,
# document info, and every `{\*...}` destination a reader may ignore.
_RTF_SKIP = re.compile(r"\{\\(?:\*|fonttbl|colortbl|stylesheet|info|listtable|"
                       r"listoverridetable|rsidtbl|generator|pict|themedata|"
                       r"colorschememapping|latentstyles|datastore)")


def _rtf_drop_groups(raw: str) -> str:
    out, i = [], 0
    while True:
        found = _RTF_SKIP.search(raw, i)
        if not found:
            out.append(raw[i:])
            return "".join(out)
        out.append(raw[i:found.start()])
        depth, j = 0, found.start()
        while j < len(raw):
            ch = raw[j]
            if ch == "\\":
                j += 2
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        i = j + 1


def _rtf_to_text(path: Path) -> str:
    raw = _rtf_drop_groups(_read_text_file(path))
    text = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: bytes([int(m.group(1), 16)]).decode("cp1252", "replace"), raw)
    text = re.sub(r"\\u(-?\d+)\??", lambda m: chr(int(m.group(1)) % 65536), text)
    # A control word may carry a numeric argument (\fs24, \li-360) and ends at one space.
    text = re.sub(r"\\([a-zA-Z]+)(?:-?\d+)? ?", lambda m: _RTF_SPECIAL.get(m.group(1), ""), text)
    text = re.sub(r"\\[^a-zA-Z]", "", text)
    text = text.replace("{", "").replace("}", "")
    return _tidy(text)


# ---------------------------------------------------------------- public

def extract(path: Path) -> str:
    """Text out of a supported file. Raises ExtractError / NeedsOcr."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED:
        raise ExtractError(f"unsupported file type: {suffix or '(none)'}")
    if not path.exists():
        raise ExtractError(f"no such file: {path}")

    if suffix in TEXT_SUFFIXES:
        return _tidy(_read_text_file(path))
    if suffix in HTML_SUFFIXES:
        return _html_to_text(_read_text_file(path))
    if suffix == ".pdf":
        return _pdf_pages_to_text(path)
    if suffix == ".epub":
        return _epub_to_text(path)
    if suffix == ".docx":
        return _docx_to_text(path)
    if suffix == ".rtf":
        return _rtf_to_text(path)
    if suffix in IMAGE_SUFFIXES:
        if not ocr.available():
            raise NeedsOcr("This is an image and no OCR backend is installed.")
        return _tidy(ocr.recognize_bytes(path.read_bytes()))
    raise ExtractError(f"unsupported file type: {suffix}")


def _check_url(url: str) -> str:
    _vetted_address(url)
    return url


def _vetted_address(url: str) -> str:
    """The public address this link resolves to, or ExtractError.

    The request is then sent to this exact address: resolving again at connect
    time would let a DNS name answer "public" here and "127.0.0.1" there.
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise ExtractError("only http and https links are supported")
    host = parts.hostname
    if not host:
        raise ExtractError("that link has no host")
    try:
        addresses = [info[4][0] for info in socket.getaddrinfo(host, None)]
    except OSError as exc:
        raise ExtractError(f"could not resolve {host}: {exc}") from exc
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
                or ip.is_multicast or ip.is_unspecified):
            raise ExtractError("that link points inside this machine or network; refusing")
    if not addresses:
        raise ExtractError(f"could not resolve {host}")
    return addresses[0]


def _pinned_request(client, url: str, address: str):
    """GET `url`, connecting to `address`, with the real name for Host and TLS."""
    import httpx

    logical = httpx.URL(url)
    ip = ipaddress.ip_address(address)
    pinned = logical.copy_with(host=str(ip))
    host_header = logical.netloc.decode("ascii")
    return client.build_request("GET", pinned, headers={"Host": host_header},
                                extensions={"sni_hostname": logical.host})


def _read_capped(response) -> bytes:
    """The body, refused as soon as it passes MAX_DOWNLOAD rather than after."""
    declared = response.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_DOWNLOAD:
        raise ExtractError("that page is too large to ingest")
    chunks, total = [], 0
    for chunk in response.iter_bytes():
        total += len(chunk)
        if total > MAX_DOWNLOAD:
            raise ExtractError("that page is too large to ingest")
        chunks.append(chunk)
    return b"".join(chunks)


def extract_url(url: str, timeout: float = 10.0) -> str:
    """Fetch a link and return its readable text. Blocks internal addresses."""
    import httpx

    try:
        with httpx.Client(follow_redirects=False, timeout=timeout) as client:
            for _hop in range(MAX_REDIRECTS + 1):
                # Every hop is checked before it is requested: a public page that
                # redirects to 127.0.0.1 must never get that request sent.
                address = _vetted_address(url)
                response = client.send(_pinned_request(client, url, address), stream=True)
                try:
                    if response.is_redirect:
                        location = response.headers.get("location", "")
                        if not location:
                            raise ExtractError("that link redirected nowhere")
                        # Relative to the link as written, not the pinned address.
                        url = str(httpx.URL(url).join(location))
                        continue
                    response.raise_for_status()
                    content = _read_capped(response)
                    content_type = response.headers.get("content-type", "")
                    encoding = response.encoding
                finally:
                    response.close()
                break
            else:
                raise ExtractError("that link redirected too many times")
    except httpx.HTTPError as exc:
        raise ExtractError(f"could not fetch that link: {exc}") from exc

    if "pdf" in content_type:
        raise ExtractError("a link to a PDF: download it and drop the file instead")
    markup = content.decode(encoding or "utf-8", errors="replace")
    text = _html_to_text(markup) if ("html" in content_type or "<html" in markup[:2000].lower()) else _tidy(markup)
    if not text:
        raise ExtractError("that page had no readable text")
    return text
