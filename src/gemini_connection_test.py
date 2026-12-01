import os
from google import genai


def main():
    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is missing.")

    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

    with genai.Client(api_key=api_key) as client:
        response = client.models.generate_content(
            model=model,
            contents="Reply with exactly: SaaS Pricing Lab connection successful."
        )

    print(response.text)


if __name__ == "__main__":
    main()
