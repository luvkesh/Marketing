"""python -m mosvideo publish: put finished films in the manifest the app reads.

Several drawing jobs finish at about the same time, and each one publishes its own films as
soon as their files are in the bucket, so a long run shows its films one batch after another
and a run that is stopped keeps what it finished. Two jobs must not undo each other's lines:
the manifest is written only if it is still the one that was read (`If-Match`), otherwise it
is read and merged again.
https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html (read 2026-12-22)
"""

from __future__ import annotations

import json
import random
import time
from pathlib import Path
from typing import Any

from mosvideo.build import log, merged

KEY = "manifest.json"
TRIES = 12
# 412: somebody wrote it since it was read. 409: somebody is writing it now. 404: it was
# removed since it was read. Each one means: read it again.
CHANGED = {404, 409, 412}


def _read(s3: Any, bucket: str) -> tuple[dict[str, Any], str | None]:
    """The manifest in the bucket and its version. Only a bucket that has none counts as
    empty: any other failure stops here, or a good manifest would be replaced by a short one."""
    try:
        got = s3.get_object(Bucket=bucket, Key=KEY)
    except s3.exceptions.NoSuchKey:
        return {"videos": []}, None
    return json.loads(got["Body"].read()), got["ETag"]


def publish(
    bucket: str,
    parts: list[Path],
    out: Path | None = None,
    s3: Any = None,
    pause: float = 1.0,
    prune: bool = True,
) -> int:
    """`prune` takes videos whose script is gone out of the manifest. A run on a branch that
    may lack main's newest scripts must not (the Films workflow)."""
    import boto3
    from botocore.exceptions import ClientError

    s3 = s3 or boto3.client("s3")
    new = [json.loads(part.read_text()) for part in parts]
    for attempt in range(1, TRIES + 1):
        last, etag = _read(s3, bucket)
        body = json.dumps(merged([last, *new], prune), ensure_ascii=False, indent=1)
        condition = {"IfMatch": etag} if etag else {"IfNoneMatch": "*"}
        try:
            s3.put_object(
                Bucket=bucket,
                Key=KEY,
                Body=body.encode(),
                ContentType="application/json",
                CacheControl="no-cache",
                **condition,
            )
        except ClientError as e:
            if e.response["ResponseMetadata"]["HTTPStatusCode"] not in CHANGED:
                raise
            log(f"manifest: changed by another job, reading it again ({attempt} of {TRIES})")
            time.sleep(pause * random.uniform(0.5, 1.5) * min(attempt, 5))
            continue
        ids = sorted(v["id"] for m in new for v in m.get("videos", []))
        log(f"published: {', '.join(ids) or 'no new films'}")
        if out:
            out.write_text(body)
        return 0
    log(f"manifest: still changing after {TRIES} tries, nothing published")
    return 1
