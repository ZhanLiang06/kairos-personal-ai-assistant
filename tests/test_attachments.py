"""The image pipeline that runs before a vision model ever sees an attachment.

These are the failures that would be invisible in a reply: a receipt read
sideways because the EXIF rotation was dropped, a screenshot whose transparent
regions turned black, GPS coordinates written into a folder that is never
cleaned. Every one of them produces a plausible-looking answer, so none of them
would be caught by looking at the output.

No model is called here. The digest is a network round trip and belongs in a
manual check; everything below is deterministic.
"""

import base64
import io

import pytest
from PIL import Image

from src.api import attachments as attachment_module
from src.api.attachments import (
    AttachmentError,
    ChatImage,
    attachment_path,
    image_blocks,
    save_attachment,
    save_attachments,
)
from src.llm.image_digest import digest_context


@pytest.fixture(autouse=True)
def isolated_attachment_dir(tmp_path, monkeypatch):
    """Keep stored images out of the real data/attachments folder."""
    monkeypatch.setattr(attachment_module, "ATTACHMENT_DIR", tmp_path / "attachments")


def data_url(image: Image.Image, image_format: str = "PNG", **save_options) -> str:
    buffer = io.BytesIO()
    image.save(buffer, format=image_format, **save_options)
    mime_type = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}[image_format]
    return f"data:{mime_type};base64,{base64.b64encode(buffer.getvalue()).decode()}"


def stored_image(attachment) -> Image.Image:
    path = attachment_path(attachment.id, attachment.mime_type)
    assert path is not None
    return Image.open(path)


def test_oversized_image_is_capped_to_the_token_budget():
    attachment = save_attachment(data_url(Image.new("RGB", (4000, 3000)), "JPEG"))

    assert max(attachment.width, attachment.height) == attachment_module.MAX_IMAGE_EDGE
    # Aspect ratio survives the resize; a stretched receipt reads worse.
    assert attachment.width / attachment.height == pytest.approx(4 / 3, abs=0.01)


def test_small_image_is_left_alone():
    attachment = save_attachment(data_url(Image.new("RGB", (300, 200)), "JPEG"))

    assert (attachment.width, attachment.height) == (300, 200)


def test_exif_rotation_is_applied_before_the_resize():
    """A phone photo is stored landscape with a tag saying to rotate it.

    Pillow drops that tag on resize, so if the rotation is not applied first
    the model reads a sideways receipt and reports plausible nonsense.
    """
    image = Image.new("RGB", (400, 200), "white")
    for x in range(400):
        for y in range(20):
            image.putpixel((x, y), (255, 0, 0))  # stripe along the stored top

    exif = image.getexif()
    exif[274] = 6  # orientation: rotate 90 clockwise to display

    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif)
    encoded = base64.b64encode(buffer.getvalue()).decode()

    attachment = save_attachment(f"data:image/jpeg;base64,{encoded}")

    assert (attachment.width, attachment.height) == (200, 400), "rotation was not applied"
    with stored_image(attachment) as output:
        # Orientation 6 carries the stored top edge round to the right side.
        assert output.getpixel((output.width - 3, output.height // 2))[0] > 200


def test_exif_is_stripped_from_the_stored_file():
    """A phone stamps GPS into every photo; none of it should reach the disk."""
    image = Image.new("RGB", (100, 100), "white")
    exif = image.getexif()
    exif[271] = "SomePhoneMaker"
    exif[306] = "2026:09:18 14:32:00"

    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif)
    attachment = save_attachment(
        f"data:image/jpeg;base64,{base64.b64encode(buffer.getvalue()).decode()}"
    )

    with stored_image(attachment) as output:
        assert dict(output.getexif()) == {}


def test_transparency_is_preserved_rather_than_turned_black():
    """A resized RGBA screenshot saved as JPEG loses its transparent regions."""
    attachment = save_attachment(data_url(Image.new("RGBA", (2000, 100), (0, 0, 0, 0))))

    assert attachment.mime_type == "image/png"
    with stored_image(attachment) as output:
        assert output.convert("RGBA").getpixel((0, 0))[3] == 0


def test_opaque_image_is_stored_as_jpeg():
    attachment = save_attachment(data_url(Image.new("RGB", (100, 100), "blue")))

    assert attachment.mime_type == "image/jpeg"


def test_webp_is_re_encoded_to_something_gemini_reads():
    attachment = save_attachment(data_url(Image.new("RGB", (50, 50), "blue"), "WEBP"))

    assert attachment.mime_type in attachment_module.EXTENSION_BY_MIME_TYPE


@pytest.mark.parametrize(
    ("payload", "reason"),
    [
        ("hello", "data URL"),
        ("data:image/gif;base64," + base64.b64encode(b"GIF89a").decode(), "Unsupported"),
        ("data:image/png;base64,@@@@", "base64"),
        ("data:image/png;base64," + base64.b64encode(b"not an image").decode(), "image"),
    ],
)
def test_bad_input_is_refused_with_a_readable_reason(payload, reason):
    with pytest.raises(AttachmentError, match=reason):
        save_attachment(payload)


def test_gif_is_refused_because_the_model_cannot_read_it():
    gif = Image.new("P", (10, 10))
    buffer = io.BytesIO()
    gif.save(buffer, format="GIF")

    with pytest.raises(AttachmentError, match="Unsupported image type"):
        save_attachment(f"data:image/gif;base64,{base64.b64encode(buffer.getvalue()).decode()}")


def test_too_many_images_in_one_message_is_refused():
    one = ChatImage(data_url=data_url(Image.new("RGB", (10, 10))))

    with pytest.raises(AttachmentError, match="at most"):
        save_attachments([one] * (attachment_module.MAX_IMAGES_PER_MESSAGE + 1))


def test_a_rejected_batch_leaves_nothing_behind():
    """Half a message of evidence is worse than none: the reply looks complete."""
    good = ChatImage(data_url=data_url(Image.new("RGB", (10, 10))), name="good.png")
    bad = ChatImage(data_url="data:image/png;base64,@@@@", name="bad.png")

    with pytest.raises(AttachmentError):
        save_attachments([good, bad])

    stored = list((attachment_module.ATTACHMENT_DIR).glob("*")) if attachment_module.ATTACHMENT_DIR.exists() else []
    assert stored == []


@pytest.mark.parametrize(
    "attachment_id",
    ["../../../../etc/passwd", "not-hex", "", "a" * 31, "../" + "a" * 32],
)
def test_attachment_ids_that_are_not_ids_resolve_to_nothing(attachment_id):
    assert attachment_path(attachment_id) is None


def test_image_blocks_skip_a_file_that_has_gone_missing():
    """A thread that lost a file should still send its text."""
    present = save_attachment(data_url(Image.new("RGB", (10, 10))))
    missing = {"id": "0" * 32, "mime_type": "image/png"}

    blocks = image_blocks([present, missing])

    assert len(blocks) == 1
    assert blocks[0]["type"] == "image"


def test_digest_context_says_it_is_a_transcription():
    """The agent must not claim to be looking at an image it cannot see."""
    context = digest_context(
        [{"id": "a" * 32, "kind": "receipt", "digest": "TOTAL RM 80.99", "fields": {"merchant": "Sunshine"}}]
    )

    assert "transcription, not the image itself" in context
    assert "Sunshine" in context
    assert "TOTAL RM 80.99" in context


def test_digest_context_still_accounts_for_an_untranscribed_image():
    """A failed digest must not make the turn look like it carried no image."""
    context = digest_context([{"id": "a" * 32, "filename": "receipt.jpg"}])

    assert "receipt.jpg" in context
    assert "no transcription available" in context


def test_digest_context_is_empty_when_there_were_no_images():
    assert digest_context([]) is None
