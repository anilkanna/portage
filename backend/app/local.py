"""The desktop version has no Redis and no Celery workers. This file does their work inside one process:
a small store for limits and counters, and threads for the tasks. The database stays the queue of record."""
import logging, threading, time
from concurrent.futures import ThreadPoolExecutor

log = logging.getLogger("portage.local")


class Store:
    """The few Redis commands that the program uses."""
    def __init__(self): self.lock, self.v, self.end = threading.RLock(), {}, {}

    def _live(self, k):
        if self.end.get(k, 1e18) < time.time(): self.v.pop(k, None); self.end.pop(k, None)
        if len(self.end) > 5000:
            t = time.time()
            for x in [x for x, e in self.end.items() if e < t]: self.v.pop(x, None); self.end.pop(x, None)

    def ping(self): return True
    def incr(self, k):
        with self.lock: self._live(k); self.v[k] = self.v.get(k, 0) + 1; return self.v[k]
    def expire(self, k, seconds):
        with self.lock: self.end[k] = time.time() + seconds
    def hincrby(self, k, field, n):
        with self.lock: h = self.v.setdefault(k, {}); h[field] = h.get(field, 0) + n
    def hgetall(self, k):
        with self.lock: return {a.encode(): b for a, b in self.v.get(k, {}).items()}
    def llen(self, queue): return pool.waiting(queue)

    def bucket(self, scope, key, rate, cap, cost):
        """Same rules as the script in providers/limiter.py. Returns the seconds to wait."""
        with self.lock:
            now, k, p = time.time(), f"rl:{scope}:{key}", f"rlp:{scope}:{key}"
            if self.v.get(p, 0) > now: return self.v[p] - now
            self._live(k); cost = min(cost, cap); tok, ts, f = self.v.get(k, (cap, now, 1.0))
            f = min(1, f + (now - ts) * .005); tok = min(cap, tok + (now - ts) * rate * f); wait = 0
            if tok >= cost: tok -= cost
            else: wait = (cost - tok) / (rate * f)
            self.v[k] = (tok, now, f); self.end[k] = now + 900
            return wait

    def penalize(self, scope, key, seconds):
        with self.lock:
            k, p, now = f"rl:{scope}:{key}", f"rlp:{scope}:{key}", time.time()
            if k in self.v: tok, ts, f = self.v[k]; self.v[k] = (tok, ts, max(.05, f / 2))
            self.v[p] = now + seconds; self.end[p] = now + seconds + 5


class Pool:
    def __init__(self): self.pools, self.sizes = {}, {"migrate": 6, "default": 4, "clock": 1}; self.lock = threading.Lock()

    def submit(self, queue, fn, args, countdown=0):
        if countdown:
            t = threading.Timer(countdown, self.submit, (queue, fn, args)); t.daemon = True; t.start(); return
        with self.lock:
            if queue not in self.pools: self.pools[queue] = ThreadPoolExecutor(self.sizes[queue], thread_name_prefix=queue)
        self.pools[queue].submit(self._run, fn, args)

    @staticmethod
    def _run(fn, args):
        try: fn(*args)
        except Exception: log.exception("task %s failed", getattr(fn, "__name__", "?"))

    def waiting(self, queue):
        p = self.pools.get(queue); return p._work_queue.qsize() if p else 0


store, pool = Store(), Pool()
QUEUES = {"job": "migrate", "tick": "clock", "housekeeping": "clock"}


def task_class():
    from celery import Task
    class LocalTask(Task):
        def apply_async(self, args=(), kwargs=None, countdown=0, **_): pool.submit(QUEUES.get(self.name, "default"), self.run, args or (), countdown or 0)
    return LocalTask
