"""
Unified configuration management for the Financial RAG system.

This module provides a centralized settings system that consolidates all
configuration classes and environment variables into a single, easy-to-manage
interface with proper validation and type safety.
"""

import os
from pathlib import Path
from typing import Optional, Tuple, Type
from dataclasses import dataclass, field
from dotenv import load_dotenv
import logging

# Load environment variables
load_dotenv()

logger = logging.getLogger(__name__)


@dataclass
class DatabaseSettings:
    """Database connection and behavior settings."""
    url: str
    pool_size: int = 5
    max_overflow: int = 10
    pool_timeout: int = 30
    pool_recycle: int = 3600  # 1 hour
    pool_pre_ping: bool = True
    echo: bool = False
    
    @classmethod
    def from_env(cls) -> "DatabaseSettings":
        """Create database settings from environment variables."""
        url = os.getenv("DATABASE_URL")
        if not url:
            raise ValueError(
                "DATABASE_URL environment variable is required. "
                "Copy .env.example to .env and configure your database settings."
            )
        
        return cls(
            url=url,
            echo=os.getenv("DEBUG", "False").lower() == "true"
        )


@dataclass
class SECSettings:
    """SEC EDGAR API and download settings."""
    user_agent: str
    rate_limit: float = 9.0  # Requests per second (stay below 10)
    filings_per_company: int = 3  # Number of recent filings to download per company
    api_rate_limit_delay: float = 0.1  # 100ms between API requests
    download_timeout: int = 60
    api_timeout: int = 30
    
    @classmethod
    def from_env(cls) -> "SECSettings":
        """Create SEC settings from environment variables."""
        user_agent = os.getenv("SEC_USER_AGENT")
        if not user_agent or "@" not in user_agent:
            raise ValueError(
                "SEC_USER_AGENT must be set in .env file with format 'Name email@domain.com'"
            )
        
        return cls(
            user_agent=user_agent,
            rate_limit=float(os.getenv("SEC_RATE_LIMIT", "9.0")),
            filings_per_company=int(os.getenv("SEC_FILINGS_PER_COMPANY", "3"))
        )


@dataclass
class RetrySettings:
    """Retry behavior configuration for different operation types."""
    max_attempts: int = 3
    base_delay: float = 1.0
    max_delay: float = 60.0
    backoff_multiplier: float = 2.0
    jitter: bool = True
    
    @property
    def retryable_exceptions(self):
        """Default retryable exceptions."""
        import requests
        from sqlalchemy.exc import SQLAlchemyError
        from utils.retry_handler import RetryableError
        return (
            requests.RequestException,
            SQLAlchemyError,
            RetryableError,
            OSError,
            TimeoutError
        )
    
    # Pre-defined retry configurations for different contexts
    @classmethod
    def for_sec_api(cls) -> "RetrySettings":
        """Retry settings optimized for SEC API calls."""
        return cls(
            max_attempts=3,
            base_delay=1.0,
            max_delay=30.0,
            backoff_multiplier=2.0,
            jitter=True
        )
    
    @classmethod
    def for_database(cls) -> "RetrySettings":
        """Retry settings optimized for database operations."""
        return cls(
            max_attempts=3,
            base_delay=0.5,
            max_delay=10.0,
            backoff_multiplier=2.0,
            jitter=True
        )
    
    @classmethod
    def for_file_operations(cls) -> "RetrySettings":
        """Retry settings optimized for file I/O."""
        return cls(
            max_attempts=3,
            base_delay=0.1,
            max_delay=5.0,
            backoff_multiplier=1.5,
            jitter=False
        )


@dataclass
class StorageSettings:
    """File storage and path configuration."""
    data_root: Path
    raw_html_path: Path = field(init=False)
    parsed_markdown_path: Path = field(init=False)
    temp_path: Path = field(init=False)
    
    def __post_init__(self):
        """Initialize derived paths."""
        self.raw_html_path = self.data_root / "raw_html"
        self.parsed_markdown_path = self.data_root / "parsed_markdown"
        self.temp_path = self.data_root / "temp"
        
        # Ensure directories exist
        for path in [self.raw_html_path, self.parsed_markdown_path, self.temp_path]:
            path.mkdir(parents=True, exist_ok=True)
    
    @classmethod
    def from_env(cls) -> "StorageSettings":
        """Create storage settings from environment variables."""
        data_root = Path(os.getenv("DATA_ROOT_PATH", "./data"))
        return cls(data_root=data_root)


@dataclass
class LoggingSettings:
    """Logging configuration."""
    level: str = "INFO"
    format: str = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    file_path: Optional[Path] = None
    max_file_size: int = 10 * 1024 * 1024  # 10MB
    backup_count: int = 5
    
    @classmethod
    def from_env(cls) -> "LoggingSettings":
        """Create logging settings from environment variables."""
        return cls(
            level=os.getenv("LOG_LEVEL", "INFO"),
            file_path=Path(os.getenv("LOG_FILE_PATH")) if os.getenv("LOG_FILE_PATH") else None
        )


class Settings:
    """
    Unified settings manager for the Financial RAG system.
    
    This class provides a single point of access to all configuration settings,
    with proper validation, type safety, and environment variable loading.
    
    Usage:
        settings = Settings()
        db_url = settings.database.url
        sec_agent = settings.sec.user_agent
        retry_config = settings.retry.for_sec_api()
    """
    
    def __init__(self):
        """Initialize all settings from environment variables."""
        try:
            self.database = DatabaseSettings.from_env()
            self.sec = SECSettings.from_env()
            self.storage = StorageSettings.from_env()
            self.logging = LoggingSettings.from_env()
            self.retry = RetrySettings()  # Default retry settings, use class methods for specific contexts
            
            # Configure logging based on settings
            self._configure_logging()
            
            logger.info("Settings initialized successfully")
            logger.debug(f"Database URL configured: {self.database.url.split('@')[0]}@***")
            logger.debug(f"SEC user agent: {self.sec.user_agent}")
            logger.debug(f"Data root: {self.storage.data_root}")
            
        except Exception as e:
            logger.error(f"Failed to initialize settings: {e}")
            raise
    
    def _configure_logging(self):
        """Configure logging based on settings."""
        logging.basicConfig(
            level=getattr(logging, self.logging.level.upper()),
            format=self.logging.format
        )
        
        if self.logging.file_path:
            from logging.handlers import RotatingFileHandler
            file_handler = RotatingFileHandler(
                self.logging.file_path,
                maxBytes=self.logging.max_file_size,
                backupCount=self.logging.backup_count
            )
            file_handler.setFormatter(logging.Formatter(self.logging.format))
            logging.getLogger().addHandler(file_handler)
    
    def validate(self) -> bool:
        """
        Validate all settings and return True if valid.
        
        Raises:
            ValueError: If any settings are invalid
            
        Returns:
            bool: True if all settings are valid
        """
        try:
            # Validate database URL format
            if not self.database.url.startswith(('postgresql://', 'sqlite://')):
                raise ValueError(f"Invalid database URL format: {self.database.url}")
            
            # Validate SEC settings
            if self.sec.rate_limit > 10:
                raise ValueError(f"SEC rate limit too high: {self.sec.rate_limit} (max: 10)")
            
            # Validate storage paths
            if not self.storage.data_root.exists():
                raise ValueError(f"Data root path does not exist: {self.storage.data_root}")
            
            # Validate retry settings
            if self.retry.max_attempts < 1:
                raise ValueError(f"Invalid max_attempts: {self.retry.max_attempts}")
            
            logger.info("All settings validated successfully")
            return True
            
        except Exception as e:
            logger.error(f"Settings validation failed: {e}")
            raise
    
    def get_database_config(self):
        """Get database configuration in legacy format for backward compatibility."""
        from types import SimpleNamespace
        return SimpleNamespace(
            database_url=self.database.url
        )
    
    def get_download_config(self):
        """Get download configuration in legacy format for backward compatibility."""
        from types import SimpleNamespace
        return SimpleNamespace(
            user_agent=self.sec.user_agent,
            rate_limit=self.sec.rate_limit,
            max_retries=3,
            retry_backoff=2.0,
            download_timeout=self.sec.download_timeout,
            data_root=self.storage.data_root
        )
    
    def get_sec_api_config(self):
        """Get SEC API configuration in legacy format for backward compatibility."""
        from types import SimpleNamespace
        return SimpleNamespace(
            user_agent=self.sec.user_agent,
            rate_limit_delay=self.sec.api_rate_limit_delay,
            timeout_seconds=self.sec.api_timeout,
            max_retries=3,
            retry_backoff_base=2.0
        )
    
    @property
    def summary(self) -> dict:
        """Get a summary of all settings (safe for logging)."""
        return {
            "database": {
                "url": self.database.url.split('@')[0] + "@***" if '@' in self.database.url else "***",
                "pool_size": self.database.pool_size,
                "echo": self.database.echo
            },
            "sec": {
                "user_agent": self.sec.user_agent,
                "rate_limit": self.sec.rate_limit,
                "api_timeout": self.sec.api_timeout
            },
            "storage": {
                "data_root": str(self.storage.data_root),
                "raw_html": str(self.storage.raw_html_path),
                "parsed_markdown": str(self.storage.parsed_markdown_path)
            },
            "logging": {
                "level": self.logging.level,
                "file_path": str(self.logging.file_path) if self.logging.file_path else None
            }
        }


# Global settings instance - lazy loaded
_settings_instance: Optional[Settings] = None


def get_settings() -> Settings:
    """
    Get the global settings instance (singleton pattern).
    
    This ensures consistent configuration across the entire application
    and avoids repeated environment variable parsing.
    
    Returns:
        Settings: The global settings instance
    """
    global _settings_instance
    if _settings_instance is None:
        _settings_instance = Settings()
    return _settings_instance


def reload_settings() -> Settings:
    """
    Force reload settings from environment variables.
    
    Useful for testing or when environment variables change at runtime.
    
    Returns:
        Settings: The newly loaded settings instance
    """
    global _settings_instance
    _settings_instance = None
    return get_settings()