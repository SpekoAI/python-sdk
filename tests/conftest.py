import json

import pytest

from spekoai import AsyncSpeko, Speko

BASE = "https://api.test"
ROUTER = "https://router.test"


@pytest.fixture
def speko():
    client = Speko(api_key="sk_speko_test", base_url=BASE, router_url=ROUTER)
    yield client
    client.close()


@pytest.fixture
async def aspeko():
    client = AsyncSpeko(api_key="sk_speko_test", base_url=BASE, router_url=ROUTER)
    yield client
    await client.close()


def sse(*events: tuple) -> str:
    """Render (event_name, payload) pairs as an SSE body."""
    blocks = []
    for name, payload in events:
        data = payload if isinstance(payload, str) else json.dumps(payload)
        blocks.append(f"event: {name}\ndata: {data}\n\n")
    return "".join(blocks)
