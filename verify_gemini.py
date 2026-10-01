import asyncio
import os
import sys

import httpx


async def check_api(api_key: str):
    # Try x-goog-api-key header first
    headers_options = [
        {"x-goog-api-key": api_key, "Content-Type": "application/json"},
        {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    ]

    models_to_test = [
        "gemini-3.5-flash",
        "gemini-3.1-pro",
        "gemini-1.5-pro",
    ]

    async with httpx.AsyncClient() as client:
        # First test if we can list models
        for headers in headers_options:
            auth_type = "x-goog-api-key" if "x-goog-api-key" in headers else "Bearer"
            try:
                list_url = "https://generativelanguage.googleapis.com/v1beta/models"
                res = await client.get(list_url, headers=headers, timeout=10.0)
                if res.status_code == 200:
                    data = res.json()
                    models_raw = data.get("models", [])
                    available = [m.get("name", "").replace("models/", "") for m in models_raw]
                    print(
                        f"List models SUCCESS with auth {auth_type}: found {len(available)} models"
                    )
                    supported = [
                        m
                        for m in available
                        if "3.5-flash" in m or "3.1-flash" in m or "flash-latest" in m
                    ]
                    if supported:
                        models_to_test = supported + [
                            m for m in models_to_test if m not in supported
                        ]
                    break
                else:
                    err_msg = res.text[:100]
                    print(f"List models HTTP {res.status_code} with auth {auth_type}: {err_msg}")
            except Exception as e:
                print(f"List models request failed: {type(e).__name__}")

        # Now test generateContent
        for model in models_to_test:
            for headers in headers_options:
                auth_type = "x-goog-api-key" if "x-goog-api-key" in headers else "Bearer"
                url = (
                    "https://generativelanguage.googleapis.com/v1beta/models/"
                    f"{model}:generateContent"
                )
                payload = {"contents": [{"parts": [{"text": "Hello, respond with OK."}]}]}
                try:
                    response = await client.post(url, headers=headers, json=payload, timeout=15.0)
                    if response.status_code == 200:
                        data = response.json()
                        usage = data.get("usageMetadata", {})
                        print(f"SUCCESS {model} with {auth_type}")
                        print("HTTP Status: 200")
                        print(f"Token Usage: {usage}")
                        return model, auth_type
                    else:
                        err_text = response.text[:120]
                        print(
                            f"Model {model} failed ({auth_type}) "
                            f"HTTP {response.status_code}: {err_text}"
                        )
                except Exception as e:
                    print(f"Model {model} error ({auth_type}): {type(e).__name__}")

    return None, None


async def main():
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("GEMINI_API_KEY not set")
        sys.exit(1)

    model, auth_type = await check_api(api_key)
    if model:
        with open(".env", "a") as f:
            f.write(f"\nPRPILOT_GEMINI_MODEL={model}\n")
        print(f"Set PRPILOT_GEMINI_MODEL={model} in .env")
        sys.exit(0)
    else:
        print("All model checks failed.")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
