"""
Async database engine and session factory.

Pool tuning para producción (Cloud Run + Cloud SQL):
  - pool_pre_ping: valida la conexión antes de usarla — sin esto, las
    conexiones cortadas por idle timeout del proxy producen 500s aleatorios
    bajo tráfico real.
  - pool_recycle: recicla conexiones antes del idle timeout del lado servidor.
  - pool_size/max_overflow: por instancia. pool_size × max_instances de Cloud
    Run debe quedar debajo del max_connections de la Cloud SQL instance.
Todo configurable vía JANUS_DB_* (ver config.py).
"""
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from .config import settings

engine = create_async_engine(
    settings.database_url,
    echo=settings.env == "development",
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    pool_pre_ping=True,
    pool_recycle=settings.db_pool_recycle,
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_db():
    async with AsyncSessionLocal() as session:
        yield session
