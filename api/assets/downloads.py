from pathlib import Path

from django.http import FileResponse
from rest_framework.exceptions import NotFound

from .models import IMAGE_TYPES

INLINE_TYPES = {**IMAGE_TYPES, ".pdf": "application/pdf"}


def private_file_response(asset, *, download=False):
    if not asset or not asset.file:
        raise NotFound("Arquivo não encontrado.")
    filename = Path(asset.file.name).name
    content_type = INLINE_TYPES.get(Path(filename).suffix.lower())
    try:
        stream = asset.file.open("rb")
    except (FileNotFoundError, OSError) as error:
        raise NotFound("O arquivo não está disponível no armazenamento.") from error
    response = FileResponse(
        stream,
        as_attachment=download or content_type is None,
        filename=filename,
        content_type=content_type or "application/octet-stream",
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response
