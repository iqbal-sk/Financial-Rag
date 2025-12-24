"""
Database module for Financial RAG system - Unified Configuration.

This module provides all database functionality through the unified config system.
No more scattered database configuration!
"""

from typing import Optional
from sqlalchemy import create_engine, Engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.ext.declarative import declarative_base

# Base class for all models
Base = declarative_base()

# Global engine and session factory
_engine: Optional[Engine] = None
_SessionLocal: Optional[sessionmaker] = None

def get_engine() -> Engine:
    """Get database engine using unified configuration."""
    global _engine
    if _engine is None:
        from config import get_settings
        settings = get_settings()
        _engine = create_engine(
            settings.database.url,
            pool_size=settings.database.pool_size,
            max_overflow=settings.database.max_overflow,
            pool_timeout=settings.database.pool_timeout,
            pool_pre_ping=settings.database.pool_pre_ping,
            pool_recycle=settings.database.pool_recycle,
            echo=settings.database.echo
        )
    return _engine

def get_session_factory() -> sessionmaker:
    """Get session factory using unified configuration."""
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=get_engine()
        )
    return _SessionLocal

def get_session() -> Session:
    """
    Get a database session using unified configuration.
    
    Returns raw Session object - caller responsible for closing.
    """
    SessionLocal = get_session_factory()
    return SessionLocal()

def create_all_tables():
    """Create all database tables."""
    from . import models
    Base.metadata.create_all(bind=get_engine())

# Also import the improved connection manager functions for those who want better session management
from .connection_manager import (
    get_session as get_managed_session,
    get_transaction,
    get_connection_manager,
    cleanup_connections
)

__all__ = [
    "Base",
    "get_engine", 
    "get_session_factory",
    "get_session",
    "create_all_tables",
    # Advanced session management
    "get_managed_session",  # Context manager version
    "get_transaction",
    "get_connection_manager", 
    "cleanup_connections"
]