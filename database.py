"""
Database initialization and session management
"""

import logging
from sqlmodel import create_engine, SQLModel, Session
from sqlalchemy.pool import StaticPool

logger = logging.getLogger(__name__)

engine = None


def init_db(database_url: str):
    """Initialize database with all models"""
    global engine
    
    if "sqlite" in database_url:
        engine = create_engine(
            database_url,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            echo=False
        )
    else:
        engine = create_engine(
            database_url,
            echo=False,
            future=True
        )
    
    SQLModel.metadata.create_all(engine)
    logger.info(f"[✓] Database initialized: {database_url}")


def get_session():
    """Get database session"""
    with Session(engine) as session:
        yield session


def get_engine():
    """Get database engine"""
    return engine
