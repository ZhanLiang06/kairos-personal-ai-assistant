"""Image attachments for chat messages.

An image arrives inside the chat JSON as a data URL, because the rest of this
API is JSON only and one small payload beats a second multipart endpoint. It is
decoded once here, checked, conditioned for a vision model, and written to
`data/attachments/`. Everything after that point -- the database, the SSE
stream, the agent, the frontend -- refers to it by id.

Conditioning is where the accuracy comes from. A phone photo of a receipt is
stored sideways with an EXIF rotation flag that Pillow drops the moment the
image is resized, so the orientation fix has to happen before the resize or the
model reads a rotated receipt. The rest is about not spending tokens on pixels
that carry no information, and about not writing the GPS coordinates a phone
stamps on every photo into a folder that lives forever.

Keeping the bytes on disk rather than in SQLite matters for replay: a thread
with a dozen screenshots stays a small row set, and rebuilding history reads
the stored digest instead of the pixels.
"""

import base64
import binascii
import io
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from PIL import Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener

from src.userspace import current_scope

# iOS hands over the original HEIC for photos picked from the library, so
# without this every iPhone paste fails as an unreadable image.
register_heif_opener()


def attachment_dir() -> Path:
    """The calling user's image folder. Another user's ids are simply not in it."""
    return current_scope().attachments_dir


# What the composer may send. HEIC is accepted because iPhones produce it; it
# is never stored as HEIC, because normalisation re-encodes everything.
ACCEPTED_MIME_TYPES = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/heic",
    "image/heif",
}

# What may be written to disk, and the suffix each one gets. Gemini reads all
# of these directly. GIF is deliberately absent: the API does not accept it.
EXTENSION_BY_MIME_TYPE = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
}

MAX_IMAGES_PER_MESSAGE = 4
MAX_IMAGE_BYTES = 6 * 1024 * 1024

# Gemini caps an inline request at 20 MB total. This leaves room for the
# conversation history riding along in the same call.
MAX_MESSAGE_BYTES = 15 * 1024 * 1024

# Gemini bills 258 tokens per 768px tile, so detail past this point buys
# tokens rather than accuracy.
MAX_IMAGE_EDGE = 1568

DATA_URL_PATTERN = re.compile(r"^data:(?P<mime>[\w.+/-]+);base64,(?P<data>.+)$", re.DOTALL)
ATTACHMENT_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")

router = APIRouter(prefix="/api/attachments", tags=["attachments"])


class ChatImage(BaseModel):
    """One image as the composer sends it: a data URL and the file name."""

    data_url: str = Field(min_length=1, description="Base64 data URL of the image.")
    name: str | None = Field(default=None, max_length=200, description="Original filename.")


@dataclass
class Attachment:
    """What the rest of the app knows about a stored image.

    Everything from `kind` down is filled in after storage by
    `src.llm.image_digest`. It lives on the record rather than in a side table
    because it is what replays into conversation history in place of the
    pixels, and history is rebuilt from these rows.
    """

    id: str
    mime_type: str
    filename: str
    width: int
    height: int
    size_bytes: int
    kind: str | None = None
    digest: str | None = None
    fields: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class AttachmentError(ValueError):
    """A rejected upload. The message is written to be shown to the user."""


def _decode_data_url(data_url: str) -> tuple[str, bytes]:
    match = DATA_URL_PATTERN.match(data_url.strip())
    if match is None:
        raise AttachmentError("Attachment must be a base64 data URL.")

    mime_type = match.group("mime").lower()
    if mime_type not in ACCEPTED_MIME_TYPES:
        raise AttachmentError(
            f"Unsupported image type '{mime_type}'. Use PNG, JPEG, WebP or HEIC."
        )

    try:
        raw = base64.b64decode(match.group("data"), validate=True)
    except (binascii.Error, ValueError) as decode_error:
        raise AttachmentError("Attachment is not valid base64.") from decode_error

    if not raw:
        raise AttachmentError("Attachment is empty.")

    if len(raw) > MAX_IMAGE_BYTES:
        megabytes = MAX_IMAGE_BYTES // (1024 * 1024)
        raise AttachmentError(f"Image is larger than {megabytes} MB.")

    return mime_type, raw


def _normalise(raw: bytes) -> tuple[str, bytes, int, int]:
    """Condition one image for a vision model.

    Returns the mime type to store it as, the bytes to store, and the stored
    dimensions. The output format follows the image rather than the input: a
    resized screenshot with transparency saved as JPEG turns its transparent
    regions black, so anything carrying alpha stays PNG.
    """
    try:
        with Image.open(io.BytesIO(raw)) as opened:
            # Rotate to the orientation EXIF is only describing, and drop the
            # tag with it. This has to happen before the resize, which would
            # otherwise discard the tag and keep the sideways pixels.
            image = ImageOps.exif_transpose(opened) or opened
            image.load()

            width, height = image.size
            longest_edge = max(width, height)

            if longest_edge > MAX_IMAGE_EDGE:
                scale = MAX_IMAGE_EDGE / longest_edge
                image = image.resize(
                    (max(1, round(width * scale)), max(1, round(height * scale))),
                    Image.LANCZOS,
                )

            keeps_alpha = image.mode in {"RGBA", "LA"} or (
                image.mode == "P" and "transparency" in image.info
            )

            # Saving from a fresh buffer is also what strips EXIF, so the GPS
            # coordinates a phone stamps on a photo never reach the disk.
            buffer = io.BytesIO()
            if keeps_alpha:
                image.convert("RGBA").save(buffer, format="PNG", optimize=True)
                mime_type = "image/png"
            else:
                image.convert("RGB").save(buffer, format="JPEG", quality=85, optimize=True)
                mime_type = "image/jpeg"

            return mime_type, buffer.getvalue(), image.width, image.height
    except (UnidentifiedImageError, OSError, ValueError) as image_error:
        raise AttachmentError("Attachment could not be read as an image.") from image_error


def save_attachment(data_url: str, filename: str | None = None) -> Attachment:
    """Decode, check, condition and store one image."""
    _, raw = _decode_data_url(data_url)
    mime_type, stored_bytes, width, height = _normalise(raw)

    attachment_id = uuid4().hex
    folder = attachment_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{attachment_id}{EXTENSION_BY_MIME_TYPE[mime_type]}"
    path.write_bytes(stored_bytes)

    return Attachment(
        id=attachment_id,
        mime_type=mime_type,
        filename=(filename or "image").strip()[:120] or "image",
        width=width,
        height=height,
        size_bytes=len(stored_bytes),
    )


def save_attachments(images: list[ChatImage]) -> list[Attachment]:
    """Store a whole message worth of images.

    A rejection anywhere fails the batch. Half a message of evidence reaching
    the agent is worse than none of it, because the reply would look complete.
    """
    if len(images) > MAX_IMAGES_PER_MESSAGE:
        raise AttachmentError(f"Attach at most {MAX_IMAGES_PER_MESSAGE} images per message.")

    # Roughly the decoded size; base64 carries about a third of overhead.
    approximate_bytes = sum(len(image.data_url) for image in images) * 3 // 4
    if approximate_bytes > MAX_MESSAGE_BYTES:
        megabytes = MAX_MESSAGE_BYTES // (1024 * 1024)
        raise AttachmentError(f"Those images total more than {megabytes} MB.")

    stored: list[Attachment] = []
    try:
        for image in images:
            stored.append(save_attachment(image.data_url, image.name))
    except AttachmentError:
        # Nothing half-written survives a rejected batch.
        delete_attachments([attachment.id for attachment in stored])
        raise

    return stored


def attachment_path(attachment_id: str, mime_type: str | None = None) -> Path | None:
    """Locate a stored image by id, with or without knowing its type."""
    if not ATTACHMENT_ID_PATTERN.match(attachment_id or ""):
        return None

    extensions = (
        [EXTENSION_BY_MIME_TYPE[mime_type]]
        if mime_type in EXTENSION_BY_MIME_TYPE
        else list(EXTENSION_BY_MIME_TYPE.values())
    )

    folder = attachment_dir()
    for extension in extensions:
        candidate = folder / f"{attachment_id}{extension}"
        if candidate.is_file():
            return candidate

    return None


def load_attachment_base64(attachment_id: str, mime_type: str | None = None) -> str | None:
    """Read a stored image back as base64, for sending it to the model."""
    path = attachment_path(attachment_id, mime_type)
    if path is None:
        return None

    return base64.b64encode(path.read_bytes()).decode("ascii")


def image_blocks(attachments: list[Attachment | dict[str, Any]]) -> list[dict[str, Any]]:
    """Turn stored attachments into LangChain image content blocks.

    An image whose file has gone missing is dropped rather than raising: a
    thread that lost a file should still send its text.
    """
    blocks: list[dict[str, Any]] = []

    for attachment in attachments:
        record = attachment.as_dict() if isinstance(attachment, Attachment) else attachment
        if not isinstance(record, dict):
            continue

        mime_type = record.get("mime_type")
        encoded = load_attachment_base64(record.get("id", ""), mime_type)
        if encoded is None:
            continue

        blocks.append(
            {
                "type": "image",
                "base64": encoded,
                "mime_type": mime_type or "image/jpeg",
            }
        )

    return blocks


def delete_attachments(attachment_ids: list[str]) -> None:
    """Drop stored images whose conversation is gone."""
    for attachment_id in attachment_ids:
        path = attachment_path(attachment_id)
        if path is not None:
            path.unlink(missing_ok=True)


@router.get("/{attachment_id}")
def get_attachment(attachment_id: str) -> FileResponse:
    """Serve a stored image so a reopened thread can show what was sent."""
    path = attachment_path(attachment_id)
    if path is None:
        raise HTTPException(status_code=404, detail="Attachment not found.")

    media_type = next(
        (mime for mime, extension in EXTENSION_BY_MIME_TYPE.items() if extension == path.suffix),
        "application/octet-stream",
    )

    # The id is a uuid and the bytes never change, so this can be cached hard.
    return FileResponse(
        path,
        media_type=media_type,
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )
