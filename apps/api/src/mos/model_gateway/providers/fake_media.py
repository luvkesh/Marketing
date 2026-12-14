"""A deterministic image provider for local development and CI. Refused in staging and
production (see ``build_media_gateway``). The same request always gives the same bytes: a
pattern of blocks whose colours and places come from a digest of the model, the prompts
and the seed, at the size the common image models give for the aspect ratio. A prompt that
contains ``[unavailable]`` or ``[rejected]`` makes it fail that way, for tests."""

import hashlib
import io
import random

from PIL import Image, ImageDraw

from mos.model_gateway.media import GeneratedImage, ImageRequest, MediaRoute
from mos.model_gateway.types import ProviderRejectedError, ProviderUnavailableError

# Width and height per aspect ratio, about one megapixel.
SIZES = {
    "1:1": (1024, 1024),
    "4:5": (896, 1120),
    "5:4": (1120, 896),
    "2:3": (832, 1248),
    "3:2": (1248, 832),
    "9:16": (768, 1344),
    "16:9": (1344, 768),
    "21:9": (1536, 640),
    "9:21": (640, 1536),
}
BLOCKS = 24


class FakeMediaProvider:
    name = "fake"
    terms = "Test images from the fake provider; not for publication."

    async def image(self, route: MediaRoute, request: ImageRequest) -> GeneratedImage:
        if "[unavailable]" in request.prompt:
            raise ProviderUnavailableError("overloaded", "the fake provider is busy")
        if "[rejected]" in request.prompt:
            raise ProviderRejectedError("content_filtered", "the fake provider refused it")
        key = "\n".join(
            (route.model, request.prompt, request.negative_prompt or "", str(request.seed))
        )
        digest = hashlib.sha256(key.encode()).digest()
        rng = random.Random(digest)  # noqa: S311 (a picture, not a secret)
        width, height = SIZES[request.aspect_ratio]
        picture = Image.new("RGB", (width, height), tuple(digest[:3]))
        draw = ImageDraw.Draw(picture)
        for _ in range(BLOCKS):
            x, y = rng.randrange(width), rng.randrange(height)
            w, h = rng.randrange(width // 8, width // 2), rng.randrange(height // 8, height // 2)
            colour = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
            draw.rectangle((x, y, min(width - 1, x + w), min(height - 1, y + h)), fill=colour)
        out = io.BytesIO()
        if request.output_format == "jpeg":
            picture.save(out, "JPEG", quality=90)
            mime = "image/jpeg"
        else:
            picture.save(out, "PNG", optimize=False)
            mime = "image/png"
        return GeneratedImage(out.getvalue(), mime, width, height, f"fake-{digest.hex()[:12]}")
