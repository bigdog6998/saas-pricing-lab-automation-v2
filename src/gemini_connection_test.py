import os

from google import genai
from google.genai import types

from src.ai_controls import reserve_gemini_request
from src.gemini_retry import run_with_retry


def main():
    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is missing.")

    model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
    prompt = (
        "Reply with exactly: "
        "SaaS Pricing Lab connection successful."
    )
    client = genai.Client(api_key=api_key)

    def request():
        # Reserve every attempt, including retries, before network I/O.
        reserve_gemini_request(model, prompt)
        return client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(max_output_tokens=16),
        )

    try:
        response = run_with_retry(request)
    finally:
        client.close()

    result = response.text or ""

    if result.strip() != "SaaS Pricing Lab connection successful.":
        raise RuntimeError(
            "Gemini responded, but the connection test did not receive "
            "the expected confirmation."
        )

    print("Gemini connection successful.")
    print(f"Model: {model}")
    print("No website content was published or changed.")


if __name__ == "__main__":
    main()
