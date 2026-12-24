from alembic import context
from sqlalchemy import create_engine
from app.config import settings
from app.models import Base
e = create_engine(settings().owner_database_url or settings().database_url)
with e.connect() as c:
    context.configure(connection=c, target_metadata=Base.metadata, transaction_per_migration=True)
    with context.begin_transaction(): context.run_migrations()
