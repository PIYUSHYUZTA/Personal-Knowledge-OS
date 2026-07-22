import asyncio
import time
import logging
from typing import Callable, Any, Optional
from enum import Enum

logger = logging.getLogger(__name__)

class CircuitState(Enum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"

class CircuitBreakerError(Exception):
    """Exception raised when a call is blocked by the circuit breaker."""
    pass

class CircuitBreaker:
    """
    Circuit Breaker with Timeout and Limited Concurrency (Bulkhead) patterns.
    Protects application from cascading failures due to slow or failing external dependencies.
    """
    def __init__(
        self,
        name: str,
        failure_threshold: int = 3,
        recovery_timeout: float = 10.0,
        slow_call_threshold: float = 5.0,  # seconds
        max_concurrent_requests: int = 5,
    ):
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.slow_call_threshold = slow_call_threshold
        
        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.last_state_change = time.time()
        
        # Concurrency limit (bulkhead pattern)
        self.semaphore = asyncio.Semaphore(max_concurrent_requests)

    def _change_state(self, new_state: CircuitState):
        logger.warning(
            f"CircuitBreaker [{self.name}] transition: {self.state.value} -> {new_state.value}"
        )
        self.state = new_state
        self.last_state_change = time.time()
        if new_state == CircuitState.CLOSED:
            self.failure_count = 0

    async def call(self, func: Callable, *args, **kwargs) -> Any:
        now = time.time()
        
        # 1. State Check & Recovery Transition
        if self.state == CircuitState.OPEN:
            if now - self.last_state_change > self.recovery_timeout:
                self._change_state(CircuitState.HALF_OPEN)
            else:
                raise CircuitBreakerError(f"Circuit [{self.name}] is OPEN. Fast-failing.")

        # 2. Concurrency Limit (Bulkhead) & Timeout Execution
        try:
            async with self.semaphore:
                start_time = time.time()
                
                timeout_limit = self.slow_call_threshold * 3.0
                
                async with asyncio.timeout(timeout_limit):
                    if asyncio.iscoroutinefunction(func):
                        result = await func(*args, **kwargs)
                    else:
                        # For synchronous blocking calls (e.g. Anthropic sync client),
                        # run them in a thread pool executor to avoid blocking the main event loop.
                        loop = asyncio.get_running_loop()
                        result = await loop.run_in_executor(None, lambda: func(*args, **kwargs))
                
                duration = time.time() - start_time
                
                # 3. Success Handler
                if duration > self.slow_call_threshold:
                    logger.warning(f"Slow call detected in [{self.name}]: {duration:.2f}s")
                    self._handle_failure()
                else:
                    self._handle_success()
                    
                return result
                
        except asyncio.TimeoutError:
            logger.error(f"Timeout calling [{self.name}]")
            self._handle_failure()
            raise CircuitBreakerError(f"Request to [{self.name}] timed out.")
        except Exception as e:
            if not isinstance(e, CircuitBreakerError):
                logger.error(f"Error calling [{self.name}]: {e}")
                self._handle_failure()
            raise

    def sync_call(self, func: Callable, *args, **kwargs) -> Any:
        now = time.time()
        
        # 1. State Check & Recovery Transition
        if self.state == CircuitState.OPEN:
            if now - self.last_state_change > self.recovery_timeout:
                self._change_state(CircuitState.HALF_OPEN)
            else:
                raise CircuitBreakerError(f"Circuit [{self.name}] is OPEN. Fast-failing.")

        # 2. Execution
        start_time = time.time()
        try:
            result = func(*args, **kwargs)
            duration = time.time() - start_time
            
            # 3. Success Handler
            if duration > self.slow_call_threshold:
                logger.warning(f"Slow call detected in [{self.name}]: {duration:.2f}s")
                self._handle_failure()
            else:
                self._handle_success()
                
            return result
            
        except Exception as e:
            if not isinstance(e, CircuitBreakerError):
                logger.error(f"Error calling [{self.name}]: {e}")
                self._handle_failure()
            raise

    def _handle_success(self):
        if self.state == CircuitState.HALF_OPEN:
            self._change_state(CircuitState.CLOSED)
        elif self.state == CircuitState.CLOSED:
            self.failure_count = 0

    def _handle_failure(self):
        self.failure_count += 1
        if self.state == CircuitState.CLOSED and self.failure_count >= self.failure_threshold:
            self._change_state(CircuitState.OPEN)
        elif self.state == CircuitState.HALF_OPEN:
            self._change_state(CircuitState.OPEN)

# Registry to hold circuit breaker instances
_breakers = {}

def get_circuit_breaker(name: str, **kwargs) -> CircuitBreaker:
    """Get or create a CircuitBreaker instance by name."""
    if name not in _breakers:
        _breakers[name] = CircuitBreaker(name, **kwargs)
    return _breakers[name]

def clear_circuit_breakers():
    """Clear all registered circuit breakers (primarily for test isolation)."""
    global _breakers
    _breakers.clear()
