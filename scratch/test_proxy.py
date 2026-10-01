import asyncio

import httpx


async def test_proxy():
    api_key = "sk-3xwuVLrUc47rx4FYEX6hC3ePSsCNgcAXXYtqGg045M9sQKpm"
    token_key = "kP4ntJapngUMTSiGKejnNy/1gZ0w4xrx"

    payload = {
        "model": "anthropic/claude-3-5-sonnet",
        "messages": [{"role": "user", "content": "Hello"}],
        "max_tokens": 10,
    }

    combinations = [
        {"Authorization": f"Bearer {api_key}", "Token": token_key},
        {"Authorization": f"Bearer {token_key}", "Token": api_key},
        {"Authorization": f"Bearer {api_key}", "x-api-key": token_key},
        {"Authorization": f"Bearer {token_key}", "x-api-key": api_key},
        {"Authorization": f"Bearer {api_key}", "x-token": token_key},
        {"Authorization": f"Bearer {token_key}", "x-token": api_key},
        {"api-key": api_key, "token": token_key},
    ]

    async with httpx.AsyncClient() as client:
        for i, h in enumerate(combinations):
            print(f"Testing combo {i + 1}...")
            headers = {"Content-Type": "application/json", **h}
            r = await client.post(
                "https://co.agentrouter.org/v1/chat/completions", json=payload, headers=headers
            )
            print(f"R{i + 1}:", r.status_code, r.text[:100])


if __name__ == "__main__":
    asyncio.run(test_proxy())
