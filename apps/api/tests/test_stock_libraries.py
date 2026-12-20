"""Free stock libraries (backlog 4.3.4): each client reads its library's documented answers,
only licences a business may use commercially and change get through, files come only
from the library's own hosts, answers are kept 24 hours, and a busy or broken library is
reported as such beside the others."""

import httpx
import pytest

from mos.connectors.sdk import PermanentError
from mos.connectors.stock import StockError, host_allowed
from mos.connectors.stock import download as stock_download
from mos.connectors.stock.coverr import Coverr
from mos.connectors.stock.freesound import Freesound
from mos.connectors.stock.freesound import licence_of as freesound_licence
from mos.connectors.stock.openverse import Openverse
from mos.connectors.stock.pexels import Pexels
from mos.connectors.stock.pixabay import Pixabay
from mos.connectors.stock.unsplash import Unsplash
from mos.connectors.stock.wikimedia import Wikimedia
from mos.connectors.stock.wikimedia import licence_of as commons_licence
from mos.core.errors import ProblemError
from mos.creative import audio_inspect, stock
from mos.creative.inspect import InspectError
from mos.creative.stock_twin import MP3, StockWorld, wav

KEYS = stock.StockKeys(
    pexels="pexels-key",
    unsplash="unsplash-key",
    pixabay="pixabay-key",
    coverr="coverr-key",
    freesound="freesound-key",
)


@pytest.fixture(autouse=True)
def _fresh_cache() -> None:
    stock.CACHE.clear()


def test_only_keyed_libraries_are_on_and_keyless_ones_can_be_turned_off() -> None:
    assert list(stock.libraries(stock.StockKeys())) == ["openverse", "wikimedia"]
    off = stock.StockKeys(openverse=False, wikimedia=False)
    assert stock.libraries(off) == {}
    assert list(stock.libraries(KEYS)) == [
        "pexels",
        "unsplash",
        "pixabay",
        "coverr",
        "openverse",
        "wikimedia",
        "freesound",
    ]


async def test_pexels_photos_and_videos_with_credit_and_full_hd_file() -> None:
    world = StockWorld()
    async with world.client() as http:
        photos = await Pexels("pexels-key").search(http, "golden hour", "photo", 1)
        videos = await Pexels("pexels-key").search(http, "golden hour", "video", 1)
        with pytest.raises(PermanentError):
            await Pexels("wrong").search(http, "x", "photo", 1)
    first = photos.items[0]
    assert (first.title, first.creator, first.licence, first.credit_required) == (
        "Brown Rocks During Golden Hour",
        "Joey Farina",
        "pexels",
        False,
    )
    assert first.file.url.startswith("https://images.pexels.com/")
    assert photos.has_more
    clip = videos.items[0]
    # The smallest MP4 at least Full HD wide does not exist here, so the widest one.
    assert (clip.file.width, clip.file.mime, clip.duration_ms) == (1080, "video/mp4", 22_000)
    assert world.seen[0].headers["Authorization"] == "pexels-key"
    assert world.seen[0].url.params["per_page"] == "20"


async def test_unsplash_hotlinks_previews_credits_with_utm_and_reports_downloads() -> None:
    world = StockWorld()
    lib = Unsplash("unsplash-key", "autogrowx")
    async with world.client() as http:
        found = await lib.search(http, "coffee", "photo", 1)
        assert (await lib.search(http, "coffee", "video", 1)).items == []
        item = found.items[0]
        await lib.chosen(http, item)
    assert world.seen[0].headers["Authorization"] == "Client-ID unsplash-key"
    assert world.seen[0].headers["Accept-Version"] == "v1"
    assert item.preview_url == "https://images.unsplash.com/photo-LBI7cgq3pbM?ixid=abc&w=400"
    assert "ixid=abc" in item.file.url
    assert "w=2400" in item.file.url
    assert item.credit == "Photo by Gilbert Kane on Unsplash"
    assert item.credit_required
    assert item.creator_url == (
        "https://unsplash.com/@poorkane?utm_source=autogrowx&utm_medium=referral"
    )
    assert item.page_url.endswith("?utm_source=autogrowx&utm_medium=referral")
    assert world.seen[-1].url.path == "/photos/LBI7cgq3pbM/download"
    assert (item.file.width, item.file.height) == (2400, 1600)


async def test_pixabay_coverr_openverse_wikimedia_and_freesound_answers() -> None:
    world = StockWorld()
    async with world.client() as http:
        pix = await Pixabay("pixabay-key").search(http, "flower", "video", 1)
        cov = await Coverr("coverr-key").search(http, "waves", "video", 1)
        ov = await Openverse().search(http, "tea", "photo", 1)
        ov_sound = await Openverse().search(http, "rain", "sound", 1)
        wm = await Wikimedia("https://example.test/contact").search(http, "fort", "photo", 2)
        wm_sound = await Wikimedia("https://example.test/contact").search(http, "bell", "sound", 1)
        fs = await Freesound("freesound-key").search(http, "door", "sound", 1)
    assert pix.items[0].file.url.endswith("/medium.mp4")  # "large" is empty
    assert (pix.items[0].file.size_bytes, pix.items[0].duration_ms) == (6615235, 12_000)
    assert (cov.items[0].credit, cov.items[0].credit_required, cov.has_more) == (
        "Videos by Coverr (coverr.co)",
        True,
        True,
    )
    coverr_call = next(r for r in world.seen if r.url.host == "api.coverr.co")
    assert coverr_call.headers["x-api-key"] == "coverr-key"
    assert coverr_call.url.params["page"] == "0"
    assert coverr_call.url.params["urls"] == "true"
    # Openverse is asked only for accepted licences; a share-alike answer is still dropped.
    ov_call = next(r for r in world.seen if r.url.host == "api.openverse.org")
    assert ov_call.url.params["license"] == "cc0,pdm,by"
    assert [i.licence for i in ov.items] == ["cc-by", "cc0"]
    assert ov.items[0].credit == '"Tea garden" by Asha, CC BY 2.0 (flickr via Openverse)'
    assert ov_sound.items[0].file.mime == "audio/mpeg"
    assert ov_sound.items[0].duration_ms == 4200
    # Commons: share-alike left out, search order kept, author HTML made plain.
    assert [i.id for i in wm.items] == ["11", "13"]
    assert [i.licence for i in wm.items] == ["cc-by", "pdm"]
    assert wm.items[0].creator == "Ravi & Co"
    assert wm.has_more
    commons_call = next(r for r in world.seen if r.url.host == "commons.wikimedia.org")
    assert commons_call.url.params["gsroffset"] == "20"
    assert commons_call.url.params["gsrsearch"] == "fort filetype:bitmap"
    assert commons_call.headers["User-Agent"] == (
        "AutoGrowX-StockSearch/1.0 (https://example.test/contact)"
    )
    assert wm_sound.items[0].file.mime == "audio/ogg"
    # Freesound: the non-commercial sound is dropped; the MP3 preview is the file.
    assert [i.id for i in fs.items] == ["1234"]
    assert fs.items[0].file.url.endswith("-hq.mp3")
    assert fs.items[0].credit == '"Door creak" by foley_guy, CC BY (Freesound)'


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("cc0", "cc0"),
        ("pd", "pdm"),
        ("cc-by-4.0", "cc-by"),
        ("cc-by-2.5", "cc-by"),
        ("cc-by-sa-4.0", None),
        ("cc-by-nc-4.0", None),
        ("cc-by-nd-3.0", None),
        ("gfdl", None),
        ("", None),
    ],
)
def test_commons_licences(code: str, expected: str | None) -> None:
    assert commons_licence({"License": {"value": code}}) == expected


def test_commons_non_free_files_are_left_out() -> None:
    meta = {"License": {"value": "cc-by-4.0"}, "NonFree": {"value": "true"}}
    assert commons_licence(meta) is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Attribution", "cc-by"),
        ("Creative Commons 0", "cc0"),
        ("http://creativecommons.org/licenses/by/3.0/", "cc-by"),
        ("http://creativecommons.org/publicdomain/zero/1.0/", "cc0"),
        ("Attribution NonCommercial", None),
        ("http://creativecommons.org/licenses/by-nc/3.0/", None),
        ("http://creativecommons.org/licenses/sampling+/1.0/", None),
    ],
)
def test_freesound_licences(value: str, expected: str | None) -> None:
    assert freesound_licence(value) == expected


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        ("https://images.pexels.com/a.jpg", True),
        ("https://IMAGES.PEXELS.COM./a.jpg", True),
        ("https://evil.images.pexels.com/a.jpg", True),
        ("https://images.pexels.com.evil.test/a.jpg", False),
        ("http://images.pexels.com/a.jpg", False),
        ("https://images.pexels.com:8443/a.jpg", False),
        ("https://user:pw@images.pexels.com/a.jpg", False),
        ("https://169.254.169.254/latest/meta-data", False),
        ("https://[::1]/x", False),
        ("not a url", False),
    ],
)
def test_files_come_only_from_the_library_hosts(url: str, ok: bool) -> None:
    assert host_allowed(url, ("images.pexels.com",)) is ok


async def test_downloads_follow_redirects_only_to_allowed_hosts_and_stop_at_the_cap() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/to-cdn":
            return httpx.Response(302, headers={"location": "https://cdn.pixabay.com/f.jpg"})
        if request.url.path == "/away":
            return httpx.Response(302, headers={"location": "https://169.254.169.254/"})
        if request.url.path == "/big":
            return httpx.Response(200, content=b"x" * 2_000)
        if request.url.path == "/gone":
            return httpx.Response(410)
        return httpx.Response(200, content=b"bytes")

    hosts = ("pixabay.com",)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert (
            await stock_download.fetch(http, "https://pixabay.com/to-cdn", hosts, 100) == b"bytes"
        )
        for path, code in [("/away", "file_host_refused"), ("/big", "file_too_large")]:
            with pytest.raises(StockError) as raised:
                await stock_download.fetch(http, f"https://pixabay.com{path}", hosts, 1_000)
            assert raised.value.code == code
        with pytest.raises(StockError) as gone:
            await stock_download.fetch(http, "https://pixabay.com/gone", hosts, 1_000)
        assert gone.value.code == "file_unavailable"


async def test_search_interleaves_libraries_caches_and_reports_busy_ones() -> None:
    world = StockWorld()
    world.override["commons.wikimedia.org"] = lambda _r: httpx.Response(
        429, headers={"Retry-After": "30"}
    )
    libs = stock.libraries(KEYS)
    async with world.client() as http:
        found = await stock.search(libs, http, "photo", "  tea   garden ", page=1)
        calls = len(world.seen)
        again = await stock.search(libs, http, "photo", "Tea Garden", page=1)
    states = {s.source: s.state for s in found.sources}
    assert states == {
        "pexels": "ok",
        "unsplash": "ok",
        "pixabay": "ok",
        "openverse": "ok",
        "wikimedia": "busy",
    }
    busy = next(s for s in found.sources if s.source == "wikimedia")
    assert busy.retry_after_seconds == 30
    # Round robin: each library's first result before anyone's second.
    assert [i.source for i in found.items[:4]] == ["pexels", "unsplash", "pixabay", "openverse"]
    # Kept answers: only the busy library is asked again.
    assert {r.url.host for r in world.seen[calls:]} == {"commons.wikimedia.org"}
    assert [i.id for i in again.items] == [i.id for i in found.items]


async def test_search_refusals() -> None:
    libs = stock.libraries(KEYS)
    async with StockWorld().client() as http:
        for kwargs, code in [
            ({"kind": "gif", "query": "x"}, "validation_failed"),
            ({"kind": "photo", "query": "   "}, "query_required"),
            ({"kind": "photo", "query": "x", "source": "getty"}, "library_off"),
            ({"kind": "video", "query": "x", "source": "unsplash"}, "kind_not_offered"),
            ({"kind": "photo", "query": "x", "page": 21}, "validation_failed"),
        ]:
            with pytest.raises(ProblemError) as raised:
                await stock.search(libs, http, **kwargs)  # type: ignore[arg-type]
            assert raised.value.code == code


def test_sounds_are_known_by_their_bytes() -> None:
    assert audio_inspect.inspect(MP3) == audio_inspect.AudioFacts("audio/mpeg", None)
    assert audio_inspect.inspect(wav(2.0)) == audio_inspect.AudioFacts("audio/wav", 2000)
    assert audio_inspect.detect(b"OggS" + b"\x00" * 20) == "audio/ogg"
    flac = b"fLaC" + b"\x80\x00\x00\x22" + b"\x00" * 10
    # 44,100 Hz and 441,000 samples: 10 seconds.
    packed = (44_100 << 44) | (1 << 41) | (15 << 36) | 441_000
    flac += packed.to_bytes(8, "big") + b"\x00" * 16
    assert audio_inspect.inspect(flac) == audio_inspect.AudioFacts("audio/flac", 10_000)
    for data, code in [
        (b"", "empty_file"),
        (b"\x89PNG\r\n\x1a\n" + b"\x00" * 8, "unsupported_type"),
    ]:
        with pytest.raises(InspectError) as raised:
            audio_inspect.inspect(data)
        assert raised.value.code == code
