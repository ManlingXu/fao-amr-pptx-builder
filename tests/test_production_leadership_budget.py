from types import SimpleNamespace
import pytest
import httpx
from presentation_search.agent_provider import ENDPOINT
from presentation_search.leadership_budget import protect
from presentation_search.phase_evaluation import SOL, PhaseProvider


def test_dispatch_requires_reservation_and_settles_only_measured_usage():
    events = []
    reply = {"model": SOL, "service_tier": "default", "usage": {"input_tokens": 200, "output_tokens": 50,
             "input_tokens_details": {"cached_tokens": 4, "cache_write_tokens": 6,
                                      "cache_write_tokens_details": {"ttl_30m_tokens": 2, "ttl_12h_tokens": 4}}}}
    def send(url, **kwargs):
        events.append("network")
        return httpx.Response(200, json=reply)
    def control(token, operation, **fields):
        events.append(operation)
        if operation == "settle":
            assert fields["input"] == 200 and fields["write12"] == 4
    provider = SimpleNamespace(_post=send, rates=PhaseProvider.rates, cache_write_rates=PhaseProvider.cache_write_rates,
                               reservation_input_tokens=160000)
    protect(provider, "s"*40, control=control)
    kwargs = {"json": {"model": SOL, "max_output_tokens": 1800}}
    provider._post(ENDPOINT, **kwargs)
    assert events == ["reserve", "network", "settle"]
    events.clear()
    reply.clear()
    provider._post(ENDPOINT, **kwargs)
    assert events == ["reserve", "network"]
    with pytest.raises(ValueError):
        provider._post("https://invalid.invalid", **kwargs)


def test_missing_durable_authority_prevents_network_dispatch():
    events = []
    provider = SimpleNamespace(_post=lambda *a, **k: events.append("network"))
    def denied(*args, **kwargs):
        raise ValueError("closed")
    protect(provider, "s"*40, control=denied)
    with pytest.raises(ValueError, match="closed"):
        provider._post(ENDPOINT, json={"model": SOL, "max_output_tokens": 900})
    assert not events
