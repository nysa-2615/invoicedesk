"""
One thin wrapper over three providers. Whichever API key is present gets used,
so the project runs on a free Gemini key, an OpenAI key, or an Anthropic key
without a line of the pipeline changing.

The model choice barely matters here: the model only reads documents and writes
prose. Every decision is made by deterministic rules in decide.py.

Free tiers get busy, so a call that comes back "overloaded" or "rate limited"
is retried with a widening gap, and then tried against the next model in the
list before giving up.
"""
from __future__ import annotations

import base64
import os
import socket
import time

PROVIDERS = [
    ("gemini",    "GOOGLE_API_KEY",    "gemini-3.5-flash"),
    ("gemini",    "GEMINI_API_KEY",    "gemini-3.5-flash"),
    ("anthropic", "ANTHROPIC_API_KEY", "claude-sonnet-4-5"),
    ("openai",    "OPENAI_API_KEY",    "gpt-4o-mini"),
]

# Model IDs move, and free tiers get busy. Try these in order.
FALLBACKS = {
    "gemini": ["gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-flash-latest",
               "gemini-2.5-flash"],
    "anthropic": ["claude-sonnet-4-5", "claude-3-5-sonnet-latest"],
    "openai": ["gpt-4o-mini", "gpt-4o"],
}

# Worth waiting for: the service is busy, not the request wrong.
TRANSIENT = ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "OVERLOADED",
             "HIGH DEMAND", "TIMEOUT", "DEADLINE")
# Not worth waiting for: this model isn't available to this key.
MISSING = ("404", "NOT FOUND", "NOT_FOUND", "NOT SUPPORTED", "PERMISSION_DENIED")

BACKOFF = (2, 5, 12)          # seconds between attempts on a busy service


def _load_dotenv() -> None:
    """Read a .env file in the project root, without adding a dependency."""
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


def _prefer_ipv4() -> None:
    """Resolve API hostnames to IPv4 only.

    Plenty of Windows networks advertise IPv6 but cannot actually route it.
    Python then tries the AAAA record first and sits waiting for a connection
    that will never open - which looks exactly like the service being slow.
    Google, Anthropic and OpenAI are all reachable over IPv4, so pinning to it
    costs nothing and removes a whole class of hang.

    Set PREFER_IPV4=0 in .env to turn this off.
    """
    if os.environ.get("PREFER_IPV4", "1") in ("0", "false", "False"):
        return
    if getattr(socket, "_invoicedesk_ipv4", False):
        return
    original = socket.getaddrinfo

    def ipv4_only(host, port, family=0, *args, **kwargs):
        return original(host, port, socket.AF_INET, *args, **kwargs)

    socket.getaddrinfo = ipv4_only
    socket._invoicedesk_ipv4 = True


_load_dotenv()
_prefer_ipv4()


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


def _attempt(call, models: list, verbose: bool = False):
    """Run call(model_name), retrying a busy service and falling through to the
    next model when one isn't available to this key."""
    last = None
    for name in models:
        for i, wait in enumerate(BACKOFF):
            try:
                return call(name)
            except Exception as e:
                last, msg = e, str(e).upper()
                if any(t in msg for t in MISSING):
                    if verbose:
                        print(f"  {name}: not available to this key, trying the next")
                    break
                if any(t in msg for t in TRANSIENT):
                    if i == len(BACKOFF) - 1:
                        if verbose:
                            print(f"  {name}: still busy, trying the next model")
                        break
                    if verbose:
                        print(f"  {name}: busy, retrying in {wait}s")
                    time.sleep(wait)
                    continue
                raise
    raise RuntimeError(
        f"Every model was unavailable. Last error: {last}\n"
        "If this says 503 or 'high demand', the provider is busy - wait a minute "
        "and run it again. Your key is fine.")


def complete(prompt: str, image_png: bytes | None = None,
             max_tokens: int = 2000, verbose: bool = False) -> str:
    """Send a prompt, optionally with one page image. Returns the text reply."""
    provider, _ = active()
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

        def _config(budget: int, disable_thinking: bool):
            kw = dict(temperature=0, max_output_tokens=budget)
            if disable_thinking:
                # Gemini charges its own reasoning against max_output_tokens.
                # Switching it off leaves the whole budget for the answer - but
                # not every model version accepts the flag, hence the fallbacks.
                try:
                    kw["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
                except Exception:
                    return None
            return types.GenerateContentConfig(**kw)

        def call(name):
            # Shapes to try, in order: thinking off; plain; plain with a much
            # larger budget in case the model's own reasoning ate the answer.
            shapes = [(max_tokens, True), (max_tokens, False), (max_tokens * 6, False)]
            problems = []
            for budget, no_think in shapes:
                cfg = _config(budget, no_think)
                if cfg is None:
                    continue
                try:
                    resp = client.models.generate_content(
                        model=name, contents=parts, config=cfg)
                except Exception as e:
                    msg = str(e).upper()
                    if "INVALID_ARGUMENT" in msg or "400" in msg:
                        problems.append(f"rejected the request shape ({budget} tokens, "
                                        f"thinking {'off' if no_think else 'default'})")
                        continue                  # this model dislikes that config
                    raise                         # 404/503 handled by _attempt
                text = (resp.text or "").strip()
                if text:
                    return text
                reason = ""
                try:
                    reason = str(resp.candidates[0].finish_reason)
                except Exception:
                    pass
                problems.append(f"empty reply (finish_reason={reason or 'unknown'})")
                if "SAFETY" in reason.upper() or "RECITATION" in reason.upper():
                    raise RuntimeError(f"{name} blocked the prompt: {reason}")
            raise RuntimeError(f"{name}: " + "; ".join(problems))

    elif provider == "anthropic":
        from anthropic import Anthropic
        client = Anthropic()
        content = []
        if image_png:
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": "image/png",
                "data": base64.b64encode(image_png).decode()}})
        content.append({"type": "text", "text": prompt})

        def call(name):
            resp = client.messages.create(
                model=name, max_tokens=max_tokens, temperature=0,
                messages=[{"role": "user", "content": content}])
            return resp.content[0].text.strip()

    elif provider == "openai":
        from openai import OpenAI
        client = OpenAI()
        content = [{"type": "text", "text": prompt}]
        if image_png:
            content.insert(0, {"type": "image_url", "image_url": {
                "url": "data:image/png;base64," + base64.b64encode(image_png).decode()}})

        def call(name):
            resp = client.chat.completions.create(
                model=name, max_tokens=max_tokens, temperature=0,
                messages=[{"role": "user", "content": content}])
            return resp.choices[0].message.content.strip()
    else:
        raise RuntimeError(f"unknown provider {provider}")

    return _attempt(call, FALLBACKS[provider], verbose=verbose)


if __name__ == "__main__":                        # python -m pipeline.llm
    provider, model = active()
    if not provider:
        raise SystemExit(
            "No API key found.\n"
            "Create a file called .env in the project root containing one line:\n"
            "  GOOGLE_API_KEY=your-key-here")
    print(f"Key found for: {provider} (preferred model {model})")
    print("Sending a test prompt...")
    try:
        reply = complete("Reply with exactly the word: ready", max_tokens=500, verbose=True)
    except Exception as e:
        raise SystemExit(f"\nFailed: {e}")
    print(f"Reply: {reply!r}")
    print("Working." if reply else "Empty reply - check the key's quota.")
