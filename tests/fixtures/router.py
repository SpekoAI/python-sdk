"""Wire fixtures for the router, from the relayapi contract the router edge
serves: SpekoAI/gateway relayapi/openapi.json at commit
0e0f0052dd40c8cdd6aa20e0314e2f3bbfa7bc32, copied unchanged to relayapi-openapi.json.
tests/test_wire.py validates each fixture, and each body the SDK sends,
against that copy. The TypeScript SDK's test/fixtures/router.ts holds the same
objects.
"""

import json

RELAYAPI_SOURCE_COMMIT = "0e0f0052dd40c8cdd6aa20e0314e2f3bbfa7bc32"

TRANSCRIPTION = {
    "text": "hello world",
    "segments": [
        {
            "text": "hello world",
            "start_ms": 0,
            "end_ms": 900
        }
    ],
    "route": {
        "provider": "deepgram",
        "model": "nova-3",
        "region": "eu-west-1",
        "attempt_id": "att_1"
    },
    "usage": {
        "duration_ms": 900
    }
}

LLM_RESPONSE = {
    "id": "resp_1",
    "route": {
        "provider": "openai",
        "model": "gpt-4.1-mini",
        "region": "eu-west-1",
        "attempt_id": "att_2"
    },
    "output": [
        {
            "type": "message",
            "role": "assistant",
            "content": [
                {
                    "type": "text",
                    "text": "Hi!"
                }
            ]
        }
    ],
    "stop_reason": "stop",
    "usage": {
        "input_tokens": 5,
        "output_tokens": 2
    }
}

# One SSE frame per stream event schema, in order, ending with response.completed.
LLM_STREAM = [
    {
        "event": "response.created",
        "schema": "ResponseCreated",
        "data": {
            "response_id": "resp_1"
        }
    },
    {
        "event": "response.item.added",
        "schema": "ResponseItemAdded",
        "data": {
            "output_index": 0,
            "item": {
                "type": "message",
                "role": "assistant",
                "content": []
            }
        }
    },
    {
        "event": "response.text.delta",
        "schema": "ResponseTextDelta",
        "data": {
            "output_index": 0,
            "delta": "Hi"
        }
    },
    {
        "event": "response.item.completed",
        "schema": "ResponseItemCompleted",
        "data": {
            "output_index": 0,
            "item": {
                "type": "message",
                "role": "assistant",
                "content": [
                    {
                        "type": "text",
                        "text": "Hi"
                    }
                ]
            }
        }
    },
    {
        "event": "response.completed",
        "schema": "ResponseCompleted",
        "data": {
            "stop_reason": "stop",
            "usage": {
                "input_tokens": 5,
                "output_tokens": 1
            }
        }
    }
]

ROUTER_ERROR = {
    "error": {
        "code": "insufficient_credit",
        "message": "The organization has no credit left.",
        "hint": "Top up the workspace balance.",
        "retryable": False,
        "request_id": "req_1"
    }
}


def sse(frames):
    return "".join(f"event: {f['event']}\ndata: {json.dumps(f['data'])}\n\n" for f in frames)


def empty_wav() -> bytes:
    """A 44-byte PCM16 WAV header with no samples."""
    data = bytearray(44)
    data[0:4] = b"RIFF"
    data[8:12] = b"WAVE"
    data[12:16] = b"fmt "
    data[36:40] = b"data"
    return bytes(data)
