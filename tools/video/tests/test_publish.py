"""Publishing the manifest while other jobs publish theirs."""

import json
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import ClientError

from mosvideo.publish import TRIES, publish

A, B, C = "academy-director-mindset", "academy-meet-your-ai-team", "budgeting"


class NoSuchKey(Exception):
    pass


class Exceptions:
    NoSuchKey = NoSuchKey


class Bucket:
    """The two calls `publish` makes, with S3's rules for If-Match and If-None-Match.
    `meanwhile` runs between a read and the write after it: another job at work."""

    exceptions = Exceptions

    def __init__(self, videos: list[dict[str, Any]] | None = None) -> None:
        self.body = json.dumps({"videos": videos}) if videos is not None else None
        self.version = 0
        self.writes = 0
        self.meanwhile: Callable[[], None] | None = None
        self.fails: int | None = None

    def put(self, videos: list[dict[str, Any]]) -> None:
        self.body, self.version = json.dumps({"videos": videos}), self.version + 1

    def videos(self) -> dict[str, str]:
        assert self.body is not None
        return {v["id"]: v["path"] for v in json.loads(self.body)["videos"]}

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        if self.fails:
            raise error(self.fails, "GetObject")
        if self.body is None:
            raise NoSuchKey
        return {"Body": BytesIO(self.body.encode()), "ETag": f'"{self.version}"'}

    def put_object(self, Body: bytes, **given: Any) -> None:
        if self.meanwhile:
            self.meanwhile()
        if "IfMatch" in given and self.body is None:
            raise error(404, "PutObject")
        if given.get("IfMatch", f'"{self.version}"') != f'"{self.version}"':
            raise error(412, "PutObject")
        if given.get("IfNoneMatch") == "*" and self.body is not None:
            raise error(412, "PutObject")
        assert "IfMatch" in given or "IfNoneMatch" in given, "a write without a condition"
        self.body, self.version, self.writes = Body.decode(), self.version + 1, self.writes + 1


def error(status: int, call: str) -> ClientError:
    return ClientError({"Error": {}, "ResponseMetadata": {"HTTPStatusCode": status}}, call)


def film(id: str, path: str) -> dict[str, Any]:
    return {"id": id, "path": path}


@pytest.fixture
def part(tmp_path: Path) -> Path:
    path = tmp_path / "manifest-part.json"
    path.write_text(json.dumps({"videos": [film(A, "new")]}))
    return path


def test_the_first_manifest_and_one_that_stands(part: Path) -> None:
    empty = Bucket()
    assert publish("b", [part], s3=empty, pause=0) == 0
    assert empty.videos() == {A: "new"}
    full = Bucket([film(A, "old"), film(B, "old"), film("a-script-that-is-gone", "old")])
    assert publish("b", [part], s3=full, pause=0) == 0
    assert full.videos() == {A: "new", B: "old"}


def test_two_jobs_at_once_keep_each_others_films(part: Path, tmp_path: Path) -> None:
    s3 = Bucket([film(B, "old"), film(C, "old")])

    def another_job() -> None:
        s3.meanwhile = None
        s3.put([film(B, "theirs"), film(C, "old")])

    s3.meanwhile = another_job
    assert publish("b", [part], tmp_path / "copy.json", s3=s3, pause=0) == 0
    assert s3.videos() == {A: "new", B: "theirs", C: "old"}
    assert json.loads((tmp_path / "copy.json").read_text())["videos"][0]["id"] in (A, B)


def test_a_manifest_that_cannot_be_read_is_never_replaced(part: Path) -> None:
    s3 = Bucket([film(B, "old")])
    s3.fails = 403
    with pytest.raises(ClientError):
        publish("b", [part], s3=s3, pause=0)
    assert s3.writes == 0 and s3.videos() == {B: "old"}


def test_it_gives_up_when_the_manifest_never_rests(part: Path) -> None:
    s3 = Bucket([film(B, "old")])
    s3.meanwhile = lambda: s3.put([film(B, "theirs")])
    assert publish("b", [part], s3=s3, pause=0) == 1
    assert s3.writes == 0 and s3.version == TRIES
