"""Shared rate limiter. A token bucket in Redis per connection and mailbox, so that all workers together stay inside
the provider limit. Throttling answers halve the speed; it recovers slowly afterwards."""
import threading, time
import redis
from ..config import settings

LUA = """
local t=redis.call('TIME'); local now=tonumber(t[1])+tonumber(t[2])/1000000
local pause=tonumber(redis.call('GET',KEYS[2]) or '0'); if pause>now then return tostring(pause-now) end
local rate=tonumber(ARGV[1]); local cap=tonumber(ARGV[2]); local cost=math.min(tonumber(ARGV[3]),cap)
local h=redis.call('HMGET',KEYS[1],'tok','ts','f')
local f=math.min(1,(tonumber(h[3]) or 1)); local ts=tonumber(h[2]) or now; local tok=tonumber(h[1]) or cap
f=math.min(1,f+(now-ts)*0.005); tok=math.min(cap,tok+(now-ts)*rate*f)
local wait=0
if tok>=cost then tok=tok-cost else wait=(cost-tok)/(rate*f) end
redis.call('HSET',KEYS[1],'tok',tostring(tok),'ts',tostring(now),'f',tostring(f)); redis.call('EXPIRE',KEYS[1],900)
return tostring(wait)
"""
_r = None


def client():
    global _r
    if _r is None and not settings().redis_url:
        from ..local import store
        _r = store
    if _r is None:
        _r = redis.Redis.from_url(settings().redis_url, socket_timeout=5, socket_connect_timeout=5)
    return _r


def count(name: str, *labels, n=1):
    """Counters of all worker processes, shown by /metrics of the API."""
    try: client().hincrby("metrics:" + name, "|".join(labels), int(n))
    except redis.RedisError: pass


class Limiter:
    def __init__(self, scope: str, rate: float, capacity: float):
        k = settings().sim_rate_scale if settings().simulated else 1
        self.scope, self.rate, self.cap = scope, rate * k, capacity * k
        self._script = client().register_script(LUA) if settings().redis_url else None

    def acquire(self, key: str, cost: float = 1):
        while True:
            try:
                wait = client().bucket(self.scope, key, self.rate, self.cap, cost) if self._script is None else float(self._script(keys=[f"rl:{self.scope}:{key}", f"rlp:{self.scope}:{key}"], args=[self.rate, self.cap, cost]))
            except redis.RedisError:
                time.sleep(cost / self.rate)      # without Redis go slowly instead of without limit
                return
            if wait <= 0:
                return
            time.sleep(min(wait, 30) + 0.005)

    def penalize(self, key: str, seconds: float):
        if self._script is None: return client().penalize(self.scope, key, seconds)
        try:
            r, k = client(), f"rl:{self.scope}:{key}"
            f = float(r.hget(k, "f") or 1)
            r.hset(k, "f", str(max(0.05, f / 2)))
            r.set(f"rlp:{self.scope}:{key}", str(float(r.time()[0]) + seconds), ex=int(seconds) + 5)
        except redis.RedisError:
            pass


class NoLimiter:
    def acquire(self, key, cost=1): pass
    def penalize(self, key, seconds): pass
