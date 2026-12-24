"""HTTP client with retry rules shared by all adapters. Never logs bodies, tokens or message content."""
import email.utils, functools, random, time
import httpx
from ..config import settings
from .errors import ProviderError
from .limiter import count

RETRY_STATUS = {429, 500, 502, 503, 504}


def retry_after(resp) -> float:
    v = resp.headers.get("retry-after", "")
    try:
        return min(600.0, float(v))
    except ValueError:
        try:
            return max(0.0, min(600.0, email.utils.parsedate_to_datetime(v).timestamp() - time.time()))
        except (TypeError, ValueError):
            return 0.0


@functools.lru_cache(1)
def tls(): return httpx.create_ssl_context()      # reading the certificate list takes 4 ms, so it is done once per process


@functools.lru_cache(64)
def signing_key(pem: str):
    """The key is read once per process, that takes 40 ms. It stays only in memory."""
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    return load_pem_private_key(pem.encode(), None)


class Api:
    def __init__(self, provider: str, token, limiter, classify):
        self.provider, self.token, self.limiter, self.classify = provider, token, limiter, classify
        self.http = httpx.Client(verify=tls(), timeout=httpx.Timeout(120, connect=15), limits=httpx.Limits(max_connections=16), follow_redirects=False)

    def close(self): self.http.close()

    def request(self, method, url, *, user="", cost=1, params=None, json=None, content=None, headers=None, auth=True, creates=False, ok404=False, raw=False):
        """creates=True marks a call that is not safe to repeat blindly: when the outcome is unknown it raises an
        ambiguous error, and the engine first looks whether the item already exists."""
        tries, refreshed = settings().http_max_tries, False
        attempt = 0
        while True:
            attempt += 1
            self.limiter.acquire(user or "app", cost)
            h = dict(headers or {})
            if auth:
                h["Authorization"] = "Bearer " + self.token(user)
            try:
                r = self.http.request(method, url, params=params, json=json, content=content, headers=h)
            except httpx.TransportError as e:
                count("requests", self.provider, "network")
                timeout = isinstance(e, httpx.TimeoutException)
                sent = not isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout))
                err = ProviderError("api_timeout" if timeout else "network_failure", f"{type(e).__name__} on {method}", ambiguous=creates and sent)
                if err.ambiguous or attempt >= tries:
                    raise err
                self._sleep(attempt, 0)
                continue
            if r.status_code < 400:
                count("requests", self.provider, "ok")
                if raw:
                    return r
                return r.json() if r.content else {}
            if r.status_code == 404 and ok404:
                return None
            if r.status_code == 401 and auth and not refreshed:
                refreshed = True
                self.token(user, force=True)
                continue
            err = self.classify(r)
            wait = retry_after(r)
            if err.code == "api_throttling":
                count("requests", self.provider, "throttled")
                self.limiter.penalize(user or "app", max(wait, 1.0))
            else:
                count("requests", self.provider, "error")
            if creates and r.status_code in (500, 502, 504):
                err.ambiguous = True
                raise err
            if (r.status_code in RETRY_STATUS or err.code == "api_throttling") and attempt < tries:
                self._sleep(attempt, wait)
                continue
            err.retry_after = wait
            raise err

    @staticmethod
    def _sleep(attempt, wait):
        time.sleep(max(wait, min(60, 0.5 * 2 ** attempt) * random.uniform(0.5, 1)))
