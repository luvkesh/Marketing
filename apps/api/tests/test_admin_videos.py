"""The guide videos' files in the back office: what was made of each video, and a link to
download one file. For the operator only."""

import json
from collections.abc import AsyncIterator
from urllib.parse import parse_qs, urlsplit

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mos.academy import course
from mos.core.storage import S3ObjectStore
from tests.conftest import DbHandles
from tests.helpers import admin_auth, auth, make_client, new_sub
from tests.test_academy import settings_for

pytestmark = pytest.mark.integration

ADMIN = "platform-operator"
BUCKET = "mos-guide-videos-admin"
FIRST = course.courses()[0].places[0]
OLD, NEW = f"{FIRST.lesson.video_id}/old111", f"{FIRST.lesson.video_id}/new222"
MANIFEST = {
    "version": 1,
    "videos": [
        {
            "id": FIRST.lesson.video_id,
            "kind": "academy",
            "title": {"en": FIRST.lesson.title},
            "languages": ["en", "hi"],
            "bytes": {"en": 31_441_256, "hi": 30_000_000},
            "built_at": "2026-12-22T11:42:00+00:00",
            "path": NEW,
            "formats": {
                "en": {
                    # Made by an earlier build than the app's film, so it keeps its own path.
                    "uhd": {
                        "file": "en.4k.mp4",
                        "path": OLD,
                        "bytes": 170_216_719,
                        "width": 3840,
                        "height": 2160,
                    },
                    "vertical": {
                        "file": "en.9x16.mp4",
                        "path": NEW,
                        "bytes": 37_295_001,
                        "width": 1080,
                        "height": 1920,
                    },
                }
            },
        },
        {
            "id": "onboarding-first-day",
            "kind": "explainer",
            "title": {"en": "Your first day"},
            "languages": ["en"],
            "bytes": {"en": 9},
            "path": "onboarding-first-day/def456",
        },
    ],
}


@pytest.fixture
async def client(
    test_db: DbHandles, s3_store: S3ObjectStore, platform_maker: async_sessionmaker[AsyncSession]
) -> AsyncIterator[AsyncClient]:
    s3 = s3_store._client
    if BUCKET not in {b["Name"] for b in s3.list_buckets()["Buckets"]}:
        s3.create_bucket(
            Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "ap-south-1"}
        )
    s3.put_object(Bucket=BUCKET, Key="manifest.json", Body=json.dumps(MANIFEST).encode())
    settings = settings_for(s3_store, BUCKET).model_copy(
        update={"platform_admin_subjects": (ADMIN,)}
    )
    async for c in make_client(
        test_db, store=s3_store, settings=settings, platform_maker=platform_maker
    ):
        yield c


async def test_only_the_operator_sees_the_files(client: AsyncClient) -> None:
    paths = ("/admin/v1/guide-videos", f"/admin/v1/guide-videos/{FIRST.lesson.video_id}/en/uhd")
    for path in paths:
        assert (await client.get(path)).status_code == 401
        assert (await client.get(path, headers=auth(ADMIN, mfa=True))).status_code == 401
        assert (await client.get(path, headers=admin_auth(new_sub()))).status_code == 403
        assert (await client.get(path, headers=admin_auth(ADMIN))).status_code == 200


async def test_every_lesson_is_listed_in_order_with_the_files_made_of_it(
    client: AsyncClient,
) -> None:
    found = (await client.get("/admin/v1/guide-videos", headers=admin_auth(ADMIN))).json()
    assert found["unavailable"] is None
    lessons = [p for c in course.courses() for p in c.places]
    assert [v["id"] for v in found["videos"]] == [
        *(p.lesson.video_id for p in lessons),
        "onboarding-first-day",
    ]
    first = found["videos"][0]
    assert (first["chapter"], first["lesson"], first["title"]) == (1, 1, FIRST.lesson.title)
    assert [(f["language"], f["format"], f["width"], f["height"]) for f in first["files"]] == [
        ("en", "app", 1920, 1080),
        ("en", "uhd", 3840, 2160),
        ("en", "vertical", 1080, 1920),
        ("hi", "app", 1920, 1080),
    ]
    assert first["files"][1]["bytes"] == 170_216_719
    # Not made yet: listed, with no file.
    assert found["videos"][1]["files"] == []
    assert found["videos"][1]["built_at"] is None
    assert found["videos"][-1]["course"] is None


async def test_a_link_downloads_the_file_the_manifest_names(client: AsyncClient) -> None:
    base = f"/admin/v1/guide-videos/{FIRST.lesson.video_id}"
    link = (await client.get(f"{base}/en/uhd", headers=admin_auth(ADMIN))).json()
    assert link["file_name"] == f"{FIRST.lesson.video_id}-en-3840x2160.mp4"
    parts = urlsplit(link["url"])
    assert parts.path == f"/{BUCKET}/{OLD}/en.4k.mp4"
    said = parse_qs(parts.query)["response-content-disposition"]
    assert said == [f'attachment; filename="{link["file_name"]}"']
    app = (await client.get(f"{base}/hi/app", headers=admin_auth(ADMIN))).json()
    assert urlsplit(app["url"]).path == f"/{BUCKET}/{NEW}/hi.mp4"
    for missing in ("en/square", "hi/uhd", "fr/app"):
        assert (await client.get(f"{base}/{missing}", headers=admin_auth(ADMIN))).status_code == 404
    unknown = await client.get("/admin/v1/guide-videos/nothing/en/app", headers=admin_auth(ADMIN))
    assert unknown.status_code == 404
    odd = await client.get(f"{base}/en/portrait", headers=admin_auth(ADMIN))
    assert odd.status_code == 422
