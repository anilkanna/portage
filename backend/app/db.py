"""Database access. Row level security in PostgreSQL enforces tenant isolation: every transaction
announces its tenant and the policies hide everything else, even if a query forgets its filter."""
import contextlib
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from .config import settings

engine = create_engine(settings().database_url, pool_size=settings().db_pool, max_overflow=settings().db_pool,
                       pool_pre_ping=True, pool_recycle=1800, hide_parameters=True)      # no addresses in error logs
SessionLocal = sessionmaker(engine, expire_on_commit=False)
SYSTEM = "*"


@event.listens_for(Session, "after_begin")
def _announce_tenant(session, transaction, connection):
    connection.execute(text("select set_config('app.tenant', :t, true)"), {"t": str(session.info.get("tenant", ""))})


def set_tenant(db: Session, tenant) -> None:
    """Switch tenant. Ends the current transaction so that the new one carries the new tenant."""
    db.commit()
    db.info["tenant"] = str(tenant) if tenant else ""


@contextlib.contextmanager
def session_for(tenant=SYSTEM):
    db = SessionLocal()
    db.info["tenant"] = str(tenant)
    try:
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()
