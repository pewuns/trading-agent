"""Backward-compatible exports for provider quota controls."""
from data.rate_limits import RateLimitManager, TokenBudgetManager

__all__ = ["RateLimitManager", "TokenBudgetManager"]
