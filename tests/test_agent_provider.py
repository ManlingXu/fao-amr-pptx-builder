import base64
import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest


SCOPE = {"run_id": "trial", "operator_id": "private-operator", "release_id": "fixture-v1"}
TOOLS = [{"type": "function", "name": "choose", "strict": True,
          "parameters": {"type": "object", "additionalProperties": False, "required": ["ids"],
                         "properties": {"ids": {"type": "array", "items": {"type": "string"}}}}}]
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
                       "/x8AAwMCAO+jRZkAAAAASUVORK5CYII=")


class FixtureTransport:
    def __init__(self):
        self.payloads = []
        self.modify = lambda result: None
        self.timeout = False

    def __call__(self, url, *, json: dict, headers, **options):
        self.payloads.append(json)
        assert url == "https://api.openai.com/v1/responses"
        assert headers["Authorization"] == "Bearer fixture-key"
        if self.timeout:
            raise httpx.ReadTimeout("secret provider error")
        result = {"id": "resp_abc123456", "status": "completed", "model": json["model"], "service_tier": "default",
                  "usage": {"input_tokens": 100, "input_tokens_details": {"cached_tokens": 20},
                            "output_tokens": 10},
                  "output": [{"type": "function_call", "name": "choose", "arguments": '{"ids":["p1"]}'}]}
        self.modify(result)
        return httpx.Response(200, json=result, request=httpx.Request("POST", url))


def new_provider(tmp_path, transport):
    from presentation_search.agent_provider import EvaluationProvider
    return EvaluationProvider("fixture-key", ledger_path=tmp_path / "eval.sqlite3", post=transport)


def paid_call(provider, **changes):
    args = {**SCOPE, "instructions": "Select evidence.", "data": {"brief": "private fixture"},
            "tools": TOOLS, "max_output_tokens": 100}
    return provider.call(**{**args, **changes})


def test_dormant_activation_restart_scope_and_close(tmp_path):
    network = FixtureTransport()
    p = new_provider(tmp_path, network)
    with pytest.raises(ValueError):
        paid_call(p)
    p.activate(**SCOPE)
    for changed in ("run_id", "operator_id", "release_id"):
        with pytest.raises(ValueError):
            paid_call(p, **{changed: "other"})
    after_restart = new_provider(tmp_path, network)
    with pytest.raises(ValueError):
        after_restart.activate(**SCOPE)
    with pytest.raises(ValueError):
        paid_call(after_restart)
    p.close()
    with pytest.raises(ValueError):
        paid_call(p)
    with pytest.raises(ValueError):
        p.activate(**SCOPE)
    assert not network.payloads


def test_wire_schema_prices_cache_and_audit(tmp_path):
    network = FixtureTransport()
    p = new_provider(tmp_path, network)
    p.activate(**SCOPE)
    first = paid_call(p, request_id="step-1")
    first["arguments"]["ids"].clear()
    again = paid_call(p, request_id="step-1")
    assert again["cached"] and again["arguments"] == {"ids": ["p1"]}
    assert first["call_id"] == again["call_id"] and not first["cached"]
    with pytest.raises(ValueError):
        paid_call(p, request_id="step-1", data={"different": True})
    vision = paid_call(p, image_png=PNG)
    assert not vision["cached"]
    mini, nano = network.payloads
    assert mini["model"] == "gpt-5.4-mini-2026-03-17"
    assert nano["model"] == "gpt-5.4-nano-2026-03-17"
    assert nano["input"][0]["content"][-1]["image_url"] == "data:image/png;base64," + base64.b64encode(PNG).decode()
    assert mini["store"] is False and mini["service_tier"] == "default"
    assert mini["tool_choice"] == "required" and mini["parallel_tool_calls"] is False
    assert mini["tools"] == TOOLS and mini["input"][0]["role"] == "user"
    assert "private fixture" not in mini["instructions"]
    audit = p.audit()
    assert audit["calls"] == 2 and audit["cache_hits"] == 1
    assert audit["cost_usd"] == pytest.approx((80 * .75 + 20 * .075 + 10 * 4.5 +
                                               80 * .20 + 20 * .02 + 10 * 1.25) / 1e6)
    assert all(r["latency_ms"] >= 0 and r["input_tokens"] == 100 for r in audit["attempts"])
    assert all(r["http_status"] == 200 and r["response_id"] == "resp_abc123456" for r in audit["attempts"])
    assert all(item not in json.dumps(audit) for item in ("private fixture", "fixture-key", "private-operator", "p1"))


def test_call_limit_with_duplicates_and_concurrent_clients(tmp_path):
    network = FixtureTransport()
    p = new_provider(tmp_path, network)
    p.activate(**SCOPE)
    with ThreadPoolExecutor(5) as pool:
        rows = list(pool.map(lambda _: paid_call(p), range(6)))
    assert len({r["call_id"] for r in rows}) == 1
    for i in range(35):
        paid_call(p, data={"step": i})
    with pytest.raises(ValueError):
        paid_call(p, data={"step": 911})
    assert p.audit()["calls"] == len(network.payloads) == 36


def test_timeout_keeps_reserve_and_prevents_replay_or_overdraft(tmp_path):
    network = FixtureTransport()
    network.timeout = True
    p = new_provider(tmp_path, network)
    p.activate(**SCOPE)
    for i in range(12):
        with pytest.raises(ValueError) as err:
            paid_call(p, data={"step": i})
        assert "secret" not in str(err.value)
    with pytest.raises(ValueError):
        paid_call(p, data={"step": 0})
    audit = p.audit()
    assert audit["calls"] == len(network.payloads) == 9
    assert 2.7 < audit["committed_usd"] <= 3 and audit["cost_usd"] == 0
    assert all(a["input_tokens"] is None for a in audit["attempts"])


def test_image_attempt_quota_and_hosted_tool_rejection(tmp_path):
    network = FixtureTransport()
    p = new_provider(tmp_path, network)
    p.activate(**SCOPE)
    for changes in ({"tools": [{"type": "web_search"}]}, {"tools": [{**TOOLS[0], "strict": False}]},
                    {"max_output_tokens": -1}, {"image_png": b"not an image"}):
        with pytest.raises(ValueError):
            paid_call(p, **changes)
    for i in range(12):
        paid_call(p, data={"page": i}, image_png=PNG)
    with pytest.raises(ValueError):
        paid_call(p, data={"page": 13}, image_png=PNG)
    assert len(network.payloads) == 12


def test_unimplemented_schema_constraints_fail_before_network(tmp_path):
    p = new_provider(tmp_path, FixtureTransport())
    p.activate(**SCOPE)
    schema = {"type": "object", "properties": {"code": {"type": "string", "pattern": "^ABC$"}},
              "additionalProperties": False, "required": ["code"]}
    with pytest.raises(ValueError):
        paid_call(p, tools=[{**TOOLS[0], "parameters": schema}])
    assert p.audit()["calls"] == 0


@pytest.mark.parametrize("mutate", [
    lambda r: r["output"].append(r["output"][0]),
    lambda r: r["output"][0].update(name="remote_tool"),
    lambda r: r["output"][0].update(arguments='{"ids":[123]}'),
    lambda r: r["output"][0].update(arguments='{"ids":[],"extra":true}'),
    lambda r: r["output"][0].update(arguments='{"ids":["p1"],"ids":["p2"]}'),
    lambda r: r.update(status="incomplete"),
])
def test_invalid_calls_are_charged_at_reported_usage_and_never_replayed(tmp_path, mutate):
    network = FixtureTransport()
    network.modify = mutate
    p = new_provider(tmp_path, network)
    p.activate(**SCOPE)
    for _ in range(2):
        with pytest.raises(ValueError):
            paid_call(p)
    audit = p.audit()
    assert len(network.payloads) == audit["calls"] == 1
    assert 0 < audit["cost_usd"] == audit["committed_usd"] < .001


def test_unpriced_usage_never_releases_the_reservation(tmp_path):
    network = FixtureTransport()
    network.modify = lambda r: r.update(usage={"input_tokens": True, "output_tokens": -20})
    p = new_provider(tmp_path, network)
    p.activate(**SCOPE)
    with pytest.raises(ValueError):
        paid_call(p)
    assert p.audit()["committed_usd"] > .30


def test_handoff_keeps_budget_and_separates_cache_by_operator(tmp_path):
    p = new_provider(tmp_path, FixtureTransport())
    p.activate(**SCOPE)
    first = paid_call(p)
    scope = p.handoff(**SCOPE, new_operator_id="personal-owner")
    assert scope["run_id"] == SCOPE["run_id"] and scope["release_id"] == SCOPE["release_id"]
    assert not p.can_plan(**SCOPE) and p.can_plan(**scope)
    with pytest.raises(ValueError):
        paid_call(p)
    with pytest.raises(ValueError):
        p.handoff(**scope, new_operator_id="third-owner")
    new = paid_call(p, **scope)
    assert new["call_id"] != first["call_id"] and not new["cached"]
    assert p.audit()["calls"] == 2
    for i in range(34):
        paid_call(p, **scope, data=i)
    assert not p.can_plan(**scope)
