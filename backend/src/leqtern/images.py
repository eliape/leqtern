"""
Images kept on disk by their content's hash: ones the reader pasted into the chat, and plots the
model drew while answering. The chat shows them again from /api/images/{id}.
"""

import hashlib
from pathlib import Path

# The kinds of image kept, and the file suffix of each.
IMAGE_TYPES = {"image/png": ".png", "image/jpeg": ".jpg"}
# The bytes a file of each kind starts with.
SIGNATURES = {"image/png": b"\x89PNG\r\n\x1a\n", "image/jpeg": b"\xff\xd8\xff"}


def is_image(data: bytes, media_type: str) -> bool:
    """Whether `data` starts like the kind of image it is said to be."""
    return data.startswith(SIGNATURES[media_type])


def keep_image(folder: Path, data: bytes, media_type: str) -> str:
    """Save an image (PNG or JPEG) unless it is already there; returns its id."""
    image_id = hashlib.sha256(data).hexdigest()[:32] + IMAGE_TYPES[media_type]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / image_id
    if not path.exists():
        path.write_bytes(data)
    return image_id
