"""Per-platform, per-account token buckets in Redis (INTEGRATION_MATRIX.md §2).

All workers share one bucket per (platform, account). Time comes from Redis, so workers
with skewed clocks agree. A platform's Retry-After blocks the bucket until it passes.
"""

from dataclasses import dataclass

from redis.asyncio import Redis

# KEYS[1] bucket hash, KEYS[2] block key; ARGV capacity, refill per second, cost.
# Returns milliseconds to wait (0 = granted, tokens taken).
_TAKE = """
local now_s, now_us = unpack(redis.call('TIME'))
local now = now_s * 1000 + math.floor(now_us / 1000)
local blocked = tonumber(redis.call('GET', KEYS[2]) or '0')
if blocked > now then return blocked - now end
local capacity = tonumber(ARGV[1])
local rate = tonumber(ARGV[2]) / 1000
local cost = tonumber(ARGV[3])
local state = redis.call('HMGET', KEYS[1], 'tokens', 'ts')
local tokens = tonumber(state[1]) or capacity
local ts = tonumber(state[2]) or now
tokens = math.min(capacity, tokens + (now - ts) * rate)
local wait = 0
if tokens >= cost then
  tokens = tokens - cost
else
  wait = math.ceil((cost - tokens) / rate)
end
redis.call('HSET', KEYS[1], 'tokens', tostring(tokens), 'ts', tostring(now))
redis.call('PEXPIRE', KEYS[1], math.ceil(capacity / rate) + 1000)
return wait
"""

# KEYS[1] block key; ARGV milliseconds. Extends, never shortens, an existing block.
_BLOCK = """
local now_s, now_us = unpack(redis.call('TIME'))
local now = now_s * 1000 + math.floor(now_us / 1000)
local until_ms = now + tonumber(ARGV[1])
local current = tonumber(redis.call('GET', KEYS[1]) or '0')
if until_ms > current then
  redis.call('SET', KEYS[1], tostring(until_ms), 'PX', tonumber(ARGV[1]))
end
return until_ms
"""


@dataclass(frozen=True)
class BucketSpec:
    capacity: int
    refill_per_second: float

    def __post_init__(self) -> None:
        if self.capacity < 1 or self.refill_per_second <= 0:
            raise ValueError("a bucket needs capacity >= 1 and a positive refill rate")


class RateLimiter:
    def __init__(self, redis: Redis, prefix: str = "mos:rl") -> None:
        self._redis = redis
        self._prefix = prefix
        self._take = redis.register_script(_TAKE)
        self._block = redis.register_script(_BLOCK)

    def _keys(self, platform: str, account_ref: str) -> list[str]:
        base = f"{self._prefix}:{platform}:{account_ref}"
        return [f"{base}:bucket", f"{base}:blocked"]

    async def try_acquire(
        self, platform: str, account_ref: str, spec: BucketSpec, cost: int = 1
    ) -> float:
        """Take ``cost`` tokens if available. Returns 0.0 when granted, otherwise the
        seconds to wait before trying again (nothing is taken)."""
        if cost > spec.capacity:
            raise ValueError("cost exceeds bucket capacity")
        wait_ms = await self._take(
            keys=self._keys(platform, account_ref),
            args=[spec.capacity, spec.refill_per_second, cost],
        )
        return int(wait_ms) / 1000

    async def block(self, platform: str, account_ref: str, seconds: float) -> None:
        """Honour a platform's Retry-After: no calls for this account until it passes."""
        if seconds <= 0:
            return
        await self._block(
            keys=self._keys(platform, account_ref)[1:], args=[max(1, round(seconds * 1000))]
        )
