"""Reserve in the existing production Postgres budget before every leadership dispatch."""
import hashlib
import hmac
import json
import secrets
import time

import httpx

from .agent_provider import ENDPOINT, _usage
from .phase_evaluation import SOL, TEXT_OUTPUT_LIMIT

CONTROL = "https://amr-studio-demo.onrender.com/_leadership/budget"


def command(token, operation, *, transport=httpx.post, **fields):
    body = json.dumps({"operation": operation, **fields}, sort_keys=True, separators=(",", ":")).encode()
    timestamp = str(int(time.time()))
    signature = hmac.new(token.encode(), b"amr-leadership-v1\n" + timestamp.encode() + b"\n" + body,
                         hashlib.sha256).hexdigest()
    response = transport(CONTROL, content=body, headers={"Content-Type": "application/json",
                         "X-Amr-Time": timestamp, "X-Amr-Signature": signature},
                         timeout=15, follow_redirects=False)
    if response.status_code != 200:
        raise ValueError("The leadership allowance is unavailable or exhausted.")
    result = response.json()
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise ValueError("The leadership allowance could not be verified.")
    return result


def protect(provider, gateway_token, *, control=command):
    if not gateway_token or len(gateway_token) < 32 or getattr(provider, "_production_guarded", False):
        raise ValueError("A unique production budget guard is required.")
    send = provider._post

    def guarded(url, **kwargs):
        body = kwargs["json"]
        ceiling = body.get("max_output_tokens")
        if (url != ENDPOINT or body.get("model") != SOL or type(ceiling) is not int
                or not 1 <= ceiling <= TEXT_OUTPUT_LIMIT):
            raise ValueError("Only bounded leadership Sol calls are available.")
        call = secrets.token_hex(24)
        control(gateway_token, "reserve", call=call)
        response = send(url, **kwargs)
        if response.status_code == 200:
            result = response.json()
            if isinstance(result, dict):
                measured = _usage(result, SOL, ceiling, rates=provider.rates,
                                  input_limit=provider.reservation_input_tokens, write_rates=provider.cache_write_rates)
                if measured:
                    usage, writes = measured
                    control(gateway_token, "settle", call=call, input=usage[0], cached=usage[1],
                            output=usage[2], write30=writes[0], write12=writes[1])
        return response

    provider._post = guarded
    provider._production_guarded = True
