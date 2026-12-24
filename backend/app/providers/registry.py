from ..models import EncryptedCredential, ProviderConnection
from ..security import decrypt_json
from .errors import ProviderError
from .limiter import Limiter


def build(db, conn: ProviderConnection):
    cred = db.query(EncryptedCredential).filter_by(connection_id=conn.id).one_or_none()
    if not cred: raise ProviderError("auth_failure", "This connection has no stored credential. Authorise it again.")
    c, cid, det = decrypt_json(cred.ciphertext), str(conn.id), dict(conn.details or {})
    if conn.platform == "google":
        from .google import Google
        return Google(cid, c, det, Limiter(cid, 95, 300))                    # 6000 units per minute and user
    if conn.platform == "microsoft":
        from .microsoft import Microsoft
        # 10000 requests per 10 minutes and 150 MB upload per 5 minutes, for each mailbox
        return Microsoft(cid, c, det, Limiter(cid, 15, 900), Limiter(cid + ":b", 480_000, 150_000_000))
    from .imap import Archive, Imap
    return (Imap if conn.platform == "imap" else Archive)(cid, c, det)
