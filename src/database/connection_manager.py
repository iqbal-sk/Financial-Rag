"""
Database connection manager with proper resource handling and connection pooling.

Provides context managers and connection lifecycle management to prevent
resource leaks and ensure proper transaction handling.
"""

import logging
from contextlib import contextmanager
from typing import Generator, Optional
from sqlalchemy import create_engine, Engine, event
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import QueuePool
from sqlalchemy.exc import SQLAlchemyError
import time

# DatabaseConfig removed - using unified config system directly

logger = logging.getLogger(__name__)


class ConnectionManager:
    """Manages database connections with proper resource cleanup."""
    
    def __init__(self):
        # Use unified configuration system
        from config import get_settings
        self.settings = get_settings().database
        self._engine: Optional[Engine] = None
        self._session_factory: Optional[sessionmaker] = None
        self._setup_engine()
    
    def _setup_engine(self):
        """Create and configure the SQLAlchemy engine."""
        try:
            self._engine = create_engine(
                self.settings.url,
                # Connection pool configuration from unified settings
                poolclass=QueuePool,
                pool_size=self.settings.pool_size,
                max_overflow=self.settings.max_overflow,
                pool_timeout=self.settings.pool_timeout,
                pool_recycle=self.settings.pool_recycle,
                pool_pre_ping=self.settings.pool_pre_ping,
                
                # Performance settings from unified settings
                echo=self.settings.echo,
                echo_pool=False,  # Keep this hardcoded for now
                
                # Connection arguments
                connect_args={
                    "sslmode": "prefer",
                    "connect_timeout": 10,
                    "application_name": "financial-rag"
                }
            )
            
            # Set up connection event listeners
            self._setup_connection_events()
            
            # Create session factory
            self._session_factory = sessionmaker(
                bind=self._engine,
                autoflush=False,  # Manual flushing for better control
                autocommit=False,  # Explicit transaction management
                expire_on_commit=False  # Keep objects accessible after commit
            )
            
            logger.info("Database connection manager initialized successfully")
            
        except Exception as e:
            logger.error("Failed to setup database engine: %s", str(e))
            raise
    
    def _setup_connection_events(self):
        """Set up SQLAlchemy event listeners for connection monitoring."""
        
        @event.listens_for(self._engine, "connect")
        def receive_connect(dbapi_connection, connection_record):
            """Called when a new DB connection is created."""
            connection_record.info['connect_time'] = time.time()
            logger.debug("Database connection established")
        
        @event.listens_for(self._engine, "checkout")
        def receive_checkout(dbapi_connection, connection_record, connection_proxy):
            """Called when connection is retrieved from pool."""
            connection_record.info['checkout_time'] = time.time()
        
        @event.listens_for(self._engine, "checkin")
        def receive_checkin(dbapi_connection, connection_record):
            """Called when connection is returned to pool."""
            checkout_time = connection_record.info.get('checkout_time')
            if checkout_time:
                duration = time.time() - checkout_time
                if duration > 30:  # Log slow connections
                    logger.warning("Long-running connection returned to pool: %.2fs", duration)
        
        @event.listens_for(self._engine, "invalidate")
        def receive_invalidate(dbapi_connection, connection_record, exception):
            """Called when connection is invalidated."""
            logger.warning("Database connection invalidated: %s", str(exception))
    
    @contextmanager
    def get_session(self) -> Generator[Session, None, None]:
        """
        Context manager that provides a database session with automatic cleanup.
        
        Yields:
            Session: SQLAlchemy session instance
            
        Example:
            with connection_manager.get_session() as session:
                # Use session here
                session.query(Company).all()
                # Session automatically closed on exit
        """
        if not self._session_factory:
            raise RuntimeError("Connection manager not properly initialized")
        
        session = self._session_factory()
        try:
            yield session
            session.commit()
        except Exception as e:
            session.rollback()
            logger.error("Database session error, rolling back: %s", str(e))
            raise
        finally:
            session.close()
    
    @contextmanager
    def get_transaction(self) -> Generator[Session, None, None]:
        """
        Context manager for explicit transaction management.
        
        Yields:
            Session: SQLAlchemy session instance
            
        Example:
            with connection_manager.get_transaction() as session:
                # Multiple operations in single transaction
                session.add(company1)
                session.add(company2)
                # Automatically committed on successful exit
        """
        if not self._session_factory:
            raise RuntimeError("Connection manager not properly initialized")
        
        session = self._session_factory()
        transaction = session.begin()
        try:
            yield session
            transaction.commit()
        except Exception as e:
            transaction.rollback()
            logger.error("Transaction failed, rolling back: %s", str(e))
            raise
        finally:
            session.close()
    
    def get_engine(self) -> Engine:
        """Get the SQLAlchemy engine instance."""
        if not self._engine:
            raise RuntimeError("Engine not initialized")
        return self._engine
    
    def health_check(self) -> bool:
        """
        Perform a database health check.
        
        Returns:
            bool: True if database is healthy, False otherwise
        """
        try:
            with self.get_session() as session:
                # Simple query to test connectivity
                session.execute("SELECT 1")
                return True
        except SQLAlchemyError as e:
            logger.error("Database health check failed: %s", str(e))
            return False
    
    def get_connection_info(self) -> dict:
        """
        Get information about current connection pool status.
        
        Returns:
            dict: Connection pool statistics
        """
        if not self._engine:
            return {"error": "Engine not initialized"}
        
        pool = self._engine.pool
        return {
            "pool_size": pool.size(),
            "checked_in": pool.checkedin(),
            "checked_out": pool.checkedout(),
            "overflow": pool.overflow(),
            "invalid": pool.invalid()
        }
    
    def close(self):
        """Close all connections and cleanup resources."""
        if self._engine:
            self._engine.dispose()
            self._engine = None
            self._session_factory = None
            logger.info("Database connections closed")
    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


# Global connection manager instance
_connection_manager: Optional[ConnectionManager] = None


def get_connection_manager() -> ConnectionManager:
    """Get or create the global connection manager instance."""
    global _connection_manager
    
    if _connection_manager is None:
        _connection_manager = ConnectionManager()
    
    return _connection_manager


@contextmanager
def get_session() -> Generator[Session, None, None]:
    """
    Convenience function to get a database session.
    
    Yields:
        Session: SQLAlchemy session instance
    """
    manager = get_connection_manager()
    with manager.get_session() as session:
        yield session


@contextmanager
def get_transaction() -> Generator[Session, None, None]:
    """
    Convenience function to get a transaction-managed session.
    
    Yields:
        Session: SQLAlchemy session instance
    """
    manager = get_connection_manager()
    with manager.get_transaction() as session:
        yield session


def cleanup_connections():
    """Clean up global connection manager."""
    global _connection_manager
    if _connection_manager:
        _connection_manager.close()
        _connection_manager = None