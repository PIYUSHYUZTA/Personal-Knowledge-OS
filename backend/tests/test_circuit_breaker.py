import pytest
import asyncio
import time
from unittest.mock import AsyncMock, patch, MagicMock

from app.core.circuit_breaker import (
    CircuitBreaker,
    CircuitState,
    CircuitBreakerError,
    get_circuit_breaker,
    clear_circuit_breakers,
)
from app.services.llm_factory import LLMFactory, ResilientLLMProxy, LLMProvider, ModelConfig, LLMBase

@pytest.fixture(autouse=True)
def clean_breakers():
    clear_circuit_breakers()
    yield
    clear_circuit_breakers()

@pytest.mark.asyncio
async def test_circuit_breaker_flow():
    """Test standard success, failure, tripping, fast-failing, and recovery flow."""
    cb = CircuitBreaker(
        name="test-breaker",
        failure_threshold=2,
        recovery_timeout=0.5,
        slow_call_threshold=0.1,
    )
    
    assert cb.state == CircuitState.CLOSED
    
    # 1. Successful calls keep state CLOSED
    async def success_fn():
        return "success"
        
    res = await cb.call(success_fn)
    assert res == "success"
    assert cb.state == CircuitState.CLOSED
    assert cb.failure_count == 0
    
    # 2. Failing calls increment failure count
    async def fail_fn():
        raise ValueError("simulated failure")
        
    with pytest.raises(ValueError):
        await cb.call(fail_fn)
    assert cb.state == CircuitState.CLOSED
    assert cb.failure_count == 1
    
    # 3. Exceeding threshold trips the breaker (CLOSED -> OPEN)
    with pytest.raises(ValueError):
        await cb.call(fail_fn)
    assert cb.state == CircuitState.OPEN
    assert cb.failure_count == 2
    
    # 4. While OPEN, subsequent calls fast-fail immediately
    with pytest.raises(CircuitBreakerError) as exc_info:
        await cb.call(success_fn)
    assert "is OPEN" in str(exc_info.value)
    
    # 5. Wait for recovery timeout to pass
    await asyncio.sleep(0.6)
    
    # 6. Call succeeds in HALF-OPEN state, transitioning back to CLOSED
    res = await cb.call(success_fn)
    assert res == "success"
    assert cb.state == CircuitState.CLOSED
    assert cb.failure_count == 0

@pytest.mark.asyncio
async def test_circuit_breaker_slow_calls():
    """Test that slow calls cause a failure and trip the circuit breaker."""
    cb = CircuitBreaker(
        name="slow-breaker",
        failure_threshold=1,
        recovery_timeout=5.0,
        slow_call_threshold=0.1,  # 100ms threshold
    )
    
    async def slow_fn():
        await asyncio.sleep(0.2)
        return "slow"
        
    # Should complete but mark failure count and trip due to threshold = 1
    res = await cb.call(slow_fn)
    assert res == "slow"
    assert cb.state == CircuitState.OPEN

@pytest.mark.asyncio
async def test_circuit_breaker_timeout():
    """Test that calls exceeding the safety timeout limit are aborted and fail."""
    cb = CircuitBreaker(
        name="timeout-breaker",
        failure_threshold=1,
        recovery_timeout=5.0,
        slow_call_threshold=0.05,  # Timeout limit = 2 * 0.05 = 0.1s
    )
    
    async def hang_fn():
        await asyncio.sleep(0.5)
        return "hung"
        
    with pytest.raises(CircuitBreakerError) as exc_info:
        await cb.call(hang_fn)
    assert "timed out" in str(exc_info.value)
    assert cb.state == CircuitState.OPEN

@pytest.mark.asyncio
async def test_circuit_breaker_bulkhead():
    """Test concurrency limits (bulkhead pattern) of the circuit breaker."""
    cb = CircuitBreaker(
        name="bulkhead-breaker",
        failure_threshold=5,
        recovery_timeout=5.0,
        slow_call_threshold=5.0,
        max_concurrent_requests=2,  # Limit concurrency to 2
    )
    
    active_calls = 0
    max_active_calls = 0
    
    async def concurrent_fn():
        nonlocal active_calls, max_active_calls
        active_calls += 1
        max_active_calls = max(max_active_calls, active_calls)
        await asyncio.sleep(0.1)
        active_calls -= 1
        return "ok"
        
    # Execute 4 calls concurrently
    await asyncio.gather(
        cb.call(concurrent_fn),
        cb.call(concurrent_fn),
        cb.call(concurrent_fn),
        cb.call(concurrent_fn),
    )
    
    # Max active calls should be limited to 2 at any point
    assert max_active_calls <= 2

@pytest.mark.asyncio
async def test_resilient_llm_proxy_fallback():
    """Test that ResilientLLMProxy falls back to other providers on failure."""
    # Setup mock providers in LLMFactory
    mock_claude = MagicMock(spec=LLMBase)
    mock_claude.config = ModelConfig(LLMProvider.CLAUDE, "claude-3-5-sonnet-20241022", "key")
    mock_claude.generate = AsyncMock(side_effect=Exception("Claude is down"))
    
    mock_gpt4 = MagicMock(spec=LLMBase)
    mock_gpt4.config = ModelConfig(LLMProvider.GPT4, "gpt-4o", "key")
    mock_gpt4.generate = AsyncMock(return_value={"content": "GPT-4 response"})
    
    with patch.dict(LLMFactory._providers, {
        LLMProvider.CLAUDE: mock_claude,
        LLMProvider.GPT4: mock_gpt4,
    }):
        proxy = ResilientLLMProxy(LLMProvider.CLAUDE)
        
        # When Claude fails, it should seamlessly fallback to GPT-4
        res = await proxy.generate("Hello")
        assert res["content"] == "GPT-4 response"
        mock_claude.generate.assert_called_once_with("Hello", None, None, False)
        mock_gpt4.generate.assert_called_once_with("Hello", None, None, False)

@pytest.mark.asyncio
async def test_resilient_llm_proxy_all_fail():
    """Test that ResilientLLMProxy raises RuntimeError if all fallbacks fail."""
    mock_claude = MagicMock(spec=LLMBase)
    mock_claude.config = ModelConfig(LLMProvider.CLAUDE, "claude-3-5-sonnet-20241022", "key")
    mock_claude.generate = AsyncMock(side_effect=Exception("Claude is down"))
    
    mock_gpt4 = MagicMock(spec=LLMBase)
    mock_gpt4.config = ModelConfig(LLMProvider.GPT4, "gpt-4o", "key")
    mock_gpt4.generate = AsyncMock(side_effect=Exception("GPT-4 is down"))
    
    with patch.dict(LLMFactory._providers, {
        LLMProvider.CLAUDE: mock_claude,
        LLMProvider.GPT4: mock_gpt4,
    }):
        proxy = ResilientLLMProxy(LLMProvider.CLAUDE)
        
        with pytest.raises(RuntimeError) as exc_info:
            await proxy.generate("Hello")
        assert "All LLM providers failed" in str(exc_info.value)

@pytest.mark.asyncio
async def test_web_researcher_fetch_circuit_breaker():
    """Test that WebContentExtractor.fetch_url trips and recovers cleanly under the breaker."""
    from app.services.web_researcher import WebContentExtractor
    
    # Mock httpx AsyncClient.get to throw an exception to simulate failure
    with patch("httpx.AsyncClient.get", side_effect=Exception("Connection timed out")):
        # We need to call it 5 times (failure_threshold=5) to trip the breaker
        for _ in range(5):
            html, metadata = await WebContentExtractor.fetch_url("https://example.com/bad")
            assert html is None
            assert "Connection timed out" in metadata["error_message"]
            
        # 6th call should trip and report "Circuit breaker active"
        html, metadata = await WebContentExtractor.fetch_url("https://example.com/bad")
        assert html is None
        assert "Circuit breaker active" in metadata["error_message"]
