"""Central provider routing policy for text and vision operations.

Default order intentionally preserves the existing Mistral-primary/Groq-fallback
behaviour. Operation-specific order can be changed explicitly after comparative
quality and cost/usage benchmarks; quota gates are evaluated before each request.
"""


class ProviderRouter:
    DEFAULT_OPERATION_ORDER = {
        "news": ("mistral", "groq"),
        "macro": ("mistral", "groq"),
        "vision": ("mistral", "groq"),
        "text_analysis": ("mistral", "groq"),
        "ai_observer": ("mistral", "groq"),
        "ai_comparison": ("mistral", "groq"),
    }
    CAPABILITIES = {
        "mistral": frozenset({"text", "vision"}),
        "groq": frozenset({"text", "vision"}),
    }

    def __init__(self, rate_limit_manager, token_budget_manager, operation_order=None):
        self.rate_limit_manager = rate_limit_manager
        self.token_budget_manager = token_budget_manager
        self.operation_order = dict(self.DEFAULT_OPERATION_ORDER)
        if operation_order:
            for operation, providers in operation_order.items():
                self.operation_order[str(operation)] = tuple(providers)

    def candidates(self, operation, vision, messages, max_tokens):
        """Return ordered, quota-eligible providers with model capability labels."""
        capability = "vision" if vision else "text"
        order = self.operation_order.get(operation, self.operation_order["text_analysis"])
        result = []
        for provider in order:
            if capability not in self.CAPABILITIES.get(provider, frozenset()):
                continue
            if not self.rate_limit_manager.can_request(provider):
                continue
            if not self.token_budget_manager.can_request(provider, messages, max_tokens):
                continue
            result.append({"provider": provider, "capability": capability})
        return result
