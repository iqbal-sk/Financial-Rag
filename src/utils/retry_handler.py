"""
Robust retry handling with exponential backoff and circuit breaker pattern.

Provides decorators and utilities for handling transient failures in
SEC API calls, database operations, and file downloads.
"""

import time
import random
import logging
from typing import Callable, Any, Optional, Type, Union, Tuple
from functools import wraps
from enum import Enum
import requests
from sqlalchemy.exc import SQLAlchemyError

logger = logging.getLogger(__name__)


class RetryableError(Exception):
    """Base class for errors that should be retried."""
    pass


class CircuitBreakerState(Enum):
    """States for circuit breaker pattern."""
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    """Circuit breaker to prevent cascading failures."""
    
    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_timeout: float = 60.0,
        name: str = "default"
    ):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.name = name
        self.failure_count = 0
        self.last_failure_time = 0.0
        self.state = CircuitBreakerState.CLOSED
    
    def call(self, func: Callable, *args, **kwargs) -> Any:
        """Execute function through circuit breaker."""
        if self.state == CircuitBreakerState.OPEN:
            if time.time() - self.last_failure_time > self.recovery_timeout:
                self.state = CircuitBreakerState.HALF_OPEN
                logger.info("Circuit breaker %s entering half-open state", self.name)
            else:
                raise RetryableError(f"Circuit breaker {self.name} is open")
        
        try:
            result = func(*args, **kwargs)
            self._on_success()
            return result
        except Exception as e:
            self._on_failure()
            raise
    
    def _on_success(self):
        """Handle successful call."""
        if self.state == CircuitBreakerState.HALF_OPEN:
            logger.info("Circuit breaker %s recovered, closing", self.name)
        self.failure_count = 0
        self.state = CircuitBreakerState.CLOSED
    
    def _on_failure(self):
        """Handle failed call."""
        self.failure_count += 1
        self.last_failure_time = time.time()
        
        if self.failure_count >= self.failure_threshold:
            self.state = CircuitBreakerState.OPEN
            logger.warning(
                "Circuit breaker %s opened after %d failures",
                self.name, self.failure_count
            )


# RetryConfig moved to unified config system (config.settings)
# Use RetrySettings class methods: for_sec_api(), for_database(), for_file_operations()


def calculate_delay(
    attempt: int,
    base_delay: float,
    max_delay: float,
    backoff_multiplier: float,
    jitter: bool = True
) -> float:
    """
    Calculate retry delay using exponential backoff with optional jitter.
    
    Args:
        attempt: Current attempt number (0-based)
        base_delay: Base delay in seconds
        max_delay: Maximum delay in seconds
        backoff_multiplier: Multiplier for exponential backoff
        jitter: Whether to add random jitter
        
    Returns:
        float: Delay in seconds
    """
    delay = min(base_delay * (backoff_multiplier ** attempt), max_delay)
    
    if jitter:
        # Add random jitter ±25%
        jitter_amount = delay * 0.25
        delay += random.uniform(-jitter_amount, jitter_amount)
        delay = max(0, delay)  # Ensure non-negative
    
    return delay


def is_retryable_http_error(exception: Exception) -> bool:
    """
    Check if HTTP error is retryable.
    
    Args:
        exception: Exception to check
        
    Returns:
        bool: True if exception should be retried
    """
    if isinstance(exception, requests.RequestException):
        if hasattr(exception, 'response') and exception.response is not None:
            status_code = exception.response.status_code
            # Retry on server errors and rate limiting
            return status_code in (429, 500, 502, 503, 504)
        # Retry on connection errors
        return isinstance(exception, (
            requests.ConnectionError,
            requests.Timeout,
            requests.TooManyRedirects
        ))
    return False


def retry_with_backoff(
    config = None,
    circuit_breaker: Optional[CircuitBreaker] = None
):
    """
    Decorator for retrying functions with exponential backoff.
    
    Args:
        config: Retry configuration (from config.settings.RetrySettings)
        circuit_breaker: Optional circuit breaker
        
    Returns:
        Decorated function
    """
    if config is None:
        # Use unified config system
        from config import get_settings
        settings = get_settings()
        config = settings.retry
    
    def decorator(func: Callable) -> Callable:
        @wraps(func)
        def wrapper(*args, **kwargs) -> Any:
            last_exception = None
            
            for attempt in range(config.max_attempts):
                try:
                    if circuit_breaker:
                        return circuit_breaker.call(func, *args, **kwargs)
                    else:
                        return func(*args, **kwargs)
                        
                except config.retryable_exceptions as e:
                    last_exception = e
                    
                    # Don't retry on final attempt
                    if attempt == config.max_attempts - 1:
                        break
                    
                    # Check if HTTP error is retryable
                    if isinstance(e, requests.RequestException) and not is_retryable_http_error(e):
                        logger.warning("Non-retryable HTTP error: %s", str(e))
                        break
                    
                    delay = calculate_delay(
                        attempt,
                        config.base_delay,
                        config.max_delay,
                        config.backoff_multiplier,
                        config.jitter
                    )
                    
                    logger.warning(
                        "Attempt %d/%d failed: %s. Retrying in %.2fs",
                        attempt + 1, config.max_attempts, str(e), delay
                    )
                    
                    time.sleep(delay)
                
                except Exception as e:
                    # Non-retryable exception
                    logger.error("Non-retryable error in %s: %s", func.__name__, str(e))
                    raise
            
            # All retries exhausted
            logger.error(
                "All %d retry attempts failed for %s. Last error: %s",
                config.max_attempts, func.__name__, str(last_exception)
            )
            raise last_exception
        
        return wrapper
    return decorator


def retry_sec_api_call(max_attempts: int = 3):
    """
    Decorator specifically for SEC API calls with appropriate settings.
    
    Args:
        max_attempts: Maximum number of retry attempts
        
    Returns:
        Decorated function
    """
    from config import get_settings
    settings = get_settings()
    config = settings.retry.for_sec_api()
    config.max_attempts = max_attempts  # Override if specified
    
    return retry_with_backoff(config)


def retry_database_operation(max_attempts: int = 3):
    """
    Decorator specifically for database operations.
    
    Args:
        max_attempts: Maximum number of retry attempts
        
    Returns:
        Decorated function
    """
    from config import get_settings
    settings = get_settings()
    config = settings.retry.for_database()
    config.max_attempts = max_attempts  # Override if specified
    
    return retry_with_backoff(config)


def retry_file_operation(max_attempts: int = 3):
    """
    Decorator for file I/O operations.
    
    Args:
        max_attempts: Maximum number of retry attempts
        
    Returns:
        Decorated function
    """
    from config import get_settings
    settings = get_settings()
    config = settings.retry.for_file_operations()
    config.max_attempts = max_attempts  # Override if specified
    
    return retry_with_backoff(config)


# Global circuit breakers for different services
SEC_API_CIRCUIT_BREAKER = CircuitBreaker(
    failure_threshold=5,
    recovery_timeout=300.0,  # 5 minutes
    name="sec_api"
)

DATABASE_CIRCUIT_BREAKER = CircuitBreaker(
    failure_threshold=10,
    recovery_timeout=60.0,  # 1 minute
    name="database"
)


def with_circuit_breaker(circuit_breaker: CircuitBreaker):
    """
    Decorator to add circuit breaker to function calls.
    
    Args:
        circuit_breaker: Circuit breaker instance
        
    Returns:
        Decorated function
    """
    def decorator(func: Callable) -> Callable:
        @wraps(func)
        def wrapper(*args, **kwargs) -> Any:
            return circuit_breaker.call(func, *args, **kwargs)
        return wrapper
    return decorator


class RetryMetrics:
    """Collect metrics on retry behavior."""
    
    def __init__(self):
        self.total_calls = 0
        self.successful_calls = 0
        self.failed_calls = 0
        self.retry_counts = {}
        self.circuit_breaker_opens = 0
    
    def record_call(self, attempts: int, success: bool):
        """Record a function call with retry information."""
        self.total_calls += 1
        if success:
            self.successful_calls += 1
        else:
            self.failed_calls += 1
        
        self.retry_counts[attempts] = self.retry_counts.get(attempts, 0) + 1
    
    def record_circuit_breaker_open(self):
        """Record a circuit breaker opening."""
        self.circuit_breaker_opens += 1
    
    def get_stats(self) -> dict:
        """Get retry statistics."""
        return {
            "total_calls": self.total_calls,
            "successful_calls": self.successful_calls,
            "failed_calls": self.failed_calls,
            "success_rate": self.successful_calls / max(self.total_calls, 1),
            "retry_distribution": self.retry_counts,
            "circuit_breaker_opens": self.circuit_breaker_opens
        }


# Global retry metrics
RETRY_METRICS = RetryMetrics()