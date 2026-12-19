"""Streaming multipart/form-data parser for uploads.

The recording goes straight to a temp file in <data dir>/.tmp (same disk as its final place, so the
move is an atomic rename) and its SHA-256 is computed as it streams in: no second pass over the file,
and memory use stays flat however many phones upload at once.

Parts:
    file      the recording (exactly one)
    metadata  the recording's metadata JSON file (app v1.2+), kept in memory like a form field
    others    plain form fields (app v1.1 sends the metadata this way)
"""
import hashlib
import os
import uuid

from python_multipart.multipart import MultipartParser, parse_options_header

METADATA_PART = "metadata"
MAX_FIELD_BYTES = 64 * 1024
MAX_FIELDS = 64


class BadUpload(Exception):
    """The request body is not a valid upload (HTTP 400)."""


class _FilePart:
    def __init__(self, name, filename, path):
        self.name, self.filename, self.path = name, filename, path
        self.fh = open(path, "wb")
        self.digest = hashlib.sha256()
        self.size = 0


class _FieldPart:
    def __init__(self, name):
        self.name = name
        self.data = bytearray()


class UploadParser:
    def __init__(self, boundary: bytes, tmp_dir: str):
        self.tmp_dir = tmp_dir
        self.fields: dict = {}
        self.file_info = None  # {"name", "tmp_path", "size", "sha256"} once the file part is complete
        self._part = None
        self._tmp_path = None
        self._headers = {}
        self._hfield = bytearray()
        self._hvalue = bytearray()
        self._done = False
        self._parser = MultipartParser(boundary, {
            "on_part_begin": self._on_part_begin,
            "on_header_field": self._on_header_field,
            "on_header_value": self._on_header_value,
            "on_header_end": self._on_header_end,
            "on_headers_finished": self._on_headers_finished,
            "on_part_data": self._on_part_data,
            "on_part_end": self._on_part_end,
            "on_end": self._on_end,
        })

    # ----------------------------------------------------------------- feeding

    def write(self, chunk: bytes) -> None:
        try:
            self._parser.write(chunk)
        except BadUpload:
            raise
        except Exception as e:  # python-multipart's own errors: malformed body
            raise BadUpload(f"malformed multipart body: {e}") from None

    def finish(self) -> None:
        """Call after the whole body was fed. Raises BadUpload if it ended early."""
        try:
            self._parser.finalize()
        except Exception as e:
            raise BadUpload(f"malformed multipart body: {e}") from None
        if not self._done:
            raise BadUpload("truncated multipart body")

    def discard(self) -> None:
        """Removes the temp file, if any. Call whenever the upload is not saved."""
        if isinstance(self._part, _FilePart):
            self._part.fh.close()
        if self._tmp_path:
            try:
                os.remove(self._tmp_path)
            except OSError:
                pass
            self._tmp_path = None

    # ----------------------------------------------------------------- callbacks

    def _on_part_begin(self):
        self._headers = {}

    def _on_header_field(self, data, start, end):
        self._hfield += data[start:end]

    def _on_header_value(self, data, start, end):
        self._hvalue += data[start:end]

    def _on_header_end(self):
        self._headers[bytes(self._hfield).lower()] = bytes(self._hvalue)
        self._hfield.clear()
        self._hvalue.clear()

    def _on_headers_finished(self):
        _, options = parse_options_header(self._headers.get(b"content-disposition", b""))
        name = options.get(b"name", b"").decode("utf-8", "replace")
        filename = options.get(b"filename")
        if name == METADATA_PART:
            filename = None  # small JSON file: handled like a form field
        if filename is not None:
            if self.file_info is not None or self._tmp_path is not None:
                raise BadUpload("only one file per upload")
            self._tmp_path = os.path.join(self.tmp_dir, uuid.uuid4().hex + ".part")
            self._part = _FilePart(name, filename.decode("utf-8", "replace"), self._tmp_path)
        else:
            if len(self.fields) >= MAX_FIELDS:
                raise BadUpload("too many form fields")
            self._part = _FieldPart(name)

    def _on_part_data(self, data, start, end):
        part = self._part
        chunk = data[start:end]
        if isinstance(part, _FilePart):
            part.fh.write(chunk)
            part.digest.update(chunk)
            part.size += len(chunk)
        elif part is not None:
            part.data += chunk
            if len(part.data) > MAX_FIELD_BYTES:
                raise BadUpload(f"form field '{part.name}' too large")

    def _on_part_end(self):
        part, self._part = self._part, None
        if isinstance(part, _FilePart):
            part.fh.close()
            self.file_info = {
                "name": part.filename,
                "tmp_path": part.path,
                "size": part.size,
                "sha256": part.digest.hexdigest(),
            }
        elif part is not None and part.name:
            self.fields[part.name] = part.data.decode("utf-8", "replace")

    def _on_end(self):
        self._done = True

    def take_file(self) -> dict:
        """Hands the temp file over to the caller (it is no longer removed by discard())."""
        info, self._tmp_path = self.file_info, None
        return info
