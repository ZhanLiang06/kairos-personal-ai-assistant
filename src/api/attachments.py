"""Serves the images people attached to their chats."""

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from src.conversations.attachments import EXTENSION_BY_MIME_TYPE, attachment_path

router = APIRouter(prefix="/api/attachments", tags=["attachments"])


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
