import base64, hashlib, hmac, json, secrets, time
import jwt, pyotp
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from cryptography.fernet import Fernet, MultiFernet
from .config import settings

_ph = PasswordHasher()
_DUMMY = _ph.hash("not-a-real-password")


def _fernet() -> MultiFernet:
    keys = [k.strip() for k in settings().secret_key.split(",") if k.strip()]
    if not keys:
        raise RuntimeError("PORTAGE_SECRET_KEY is not set")
    return MultiFernet([Fernet(k) for k in keys])


def encrypt(data: bytes) -> bytes: return _fernet().encrypt(data)
def decrypt(data: bytes) -> bytes: return _fernet().decrypt(data)
def encrypt_json(value) -> bytes: return encrypt(json.dumps(value).encode())
def decrypt_json(data: bytes): return json.loads(decrypt(data))
def hash_password(p: str) -> str: return _ph.hash(p)
def sha(s: str) -> str: return hashlib.sha256(s.encode()).hexdigest()
def new_token() -> str: return secrets.token_urlsafe(32)


def check_password(hashed: str | None, password: str) -> bool:
    try:
        return _ph.verify(hashed or _DUMMY, password) and hashed is not None
    except (Argon2Error, InvalidHashError):
        return False


def password_problem(p: str) -> str | None:
    if len(p) < 12:
        return "Use at least 12 characters."
    if len(set(p)) < 6:
        return "Use more different characters."
    return None


def check_totp(secret: str, code: str, last_step: int) -> int | None:
    """Return the used time step, or None. A step can be used once only."""
    step, totp = int(time.time()) // 30, pyotp.TOTP(secret)
    for s in (step - 1, step, step + 1):
        if s > last_step and hmac.compare_digest(totp.at(s * 30), (code or "").strip()):
            return s
    return None


def _state_key() -> str:
    first = settings().secret_key.split(",")[0].strip()
    return hashlib.sha256(b"state:" + base64.urlsafe_b64decode(first)).hexdigest()


def sign_state(data: dict, ttl=900) -> str:
    return jwt.encode({**data, "exp": int(time.time()) + ttl}, _state_key(), "HS256")


def read_state(token: str) -> dict:
    return jwt.decode(token, _state_key(), ["HS256"])
