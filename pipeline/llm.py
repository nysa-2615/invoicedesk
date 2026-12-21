"""
One thin wrapper over three providers. Whichever API key is present gets used,
so the project runs on a free Gemini key, a paid OpenAI key, or an Anthropic
key without a line of the pipeline changing.

Order of preference is just "whatever is configured" - the model choice barely
matters here, because the model only reads documents and writes prose. Every
decision is made by deterministic rules in decide.py.
"""
from __future__ import annotations

import base64
import os

PROVIDERS = [
    ("gemini",    "GOOGLE_API_KEY",    "gemini-2.5-flash"),
    ("gemini",    "GEMINI_API_KEY",    "gemini-2.5-flash"),
    ("anthropic", "ANTHROPIC_API_KEY", "claude-sonnet-4-5"),
    ("openai",    "OPENAI_API_KEY",    "gpt-4o-mini"),
]


def _load_dotenv() -> None:
    """Read a .env file next to the project root, without adding a dependency."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()


def active() -> tuple:
    """-> (provider, model) or (None, None) if no key is configured."""
    for provider, env_var, model in PROVIDERS:
        if os.environ.get(env_var):
            return provider, model
    return None, None


def available() -> bool:
    return active()[0] is not None


def describe() -> str:
    p, m = active()
    return f"{p}:{m}" if p else "no API key configured"


def complete(prompt: str, image_png: bytes | None = None,
             max_tokens: int = 2000) -> str:
    """Send a prompt, optionally with one page image. Returns the text reply."""
    provider, model = active()
    if not provider:
        raise RuntimeError(
            "No API key found. Put GOOGLE_API_KEY (free, from aistudio.google.com/apikey), "
            "ANTHROPIC_API_KEY or OPENAI_API_KEY in a .env file in the project root.")

    if provider == "gemini":
        from google import genai
        from google.genai import types
        key = os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY")
        client = genai.Client(api_key=key)
        parts = [prompt]
        if image_png:
            parts.insert(0, types.Part.from_bytes(data=image_png, mime_type="image/png"))
        resp = client.models.generate_content(
            model=model, contents=parts,
            config=types.GenerateContentConfig(temperature=0, max_output_tokens=max_tokens))
        return (resp.text or "").strip()

    if provider == "anthropic":
        from anthropic import Anthropic
        content = []
        if image_png:
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": "image/png",
                "data": base64.b64encode(image_png).decode()}})
        content.append({"type": "text", "text": prompt})
        resp = Anthropic().messages.create(
            model=model, max_tokens=max_tokens, temperature=0,
            messages=[{"role": "user", "content": content}])
        return resp.content[0].text.strip()

    if provider == "openai":
        from openai import OpenAI
        content = [{"type": "text", "text": prompt}]
        if image_png:
            content.insert(0, {"type": "image_url", "image_url": {
                "url": "data:image/png;base64," + base64.b64encode(image_png).decode()}})
        resp = OpenAI().chat.completions.create(
            model=model, max_tokens=max_tokens, temperature=0,
            messages=[{"role": "user", "content": content}])
        return resp.choices[0].message.content.strip()

    raise RuntimeError(f"unknown provider {provider}")
