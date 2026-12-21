"""
Which models can this API key actually use?

    python scripts/check_models.py

Lists every model the key can reach that supports generateContent, then names
the first one from the project's preference list that is available.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import llm  # noqa: E402  (loads .env as a side effect)

provider, preferred = llm.active()
if not provider:
    raise SystemExit("No API key found. Check that .env exists in the project root.")
print(f"Provider: {provider}\nPreferred model: {preferred}\n")

if provider != "gemini":
    raise SystemExit("This check is written for Gemini keys.")

from google import genai  # noqa: E402

key = os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY")
print(f"Key starts with: {key[:6]}…  (length {len(key)})")
if not key.startswith("AIza"):
    print("NOTE: Google AI Studio keys normally begin 'AIza'. A key in another "
          "format usually comes from a different Google product and will not "
          "work with the Gemini API.\n")

try:
    models = list(genai.Client(api_key=key).models.list())
except Exception as e:
    raise SystemExit(
        f"Could not list models: {e}\n\n"
        "A 400 or 403 here means the key is not valid for the Gemini API.\n"
        "Go to aistudio.google.com/apikey and use 'Create API key'.")

usable = [m.name.replace("models/", "") for m in models
          if "generateContent" in (getattr(m, "supported_actions", None) or [])]
if not usable:                       # older SDKs do not report supported_actions
    usable = [m.name.replace("models/", "") for m in models]

print(f"{len(usable)} models available to this key:\n")
for name in sorted(usable):
    print("  " + name)

print()
for name in llm.FALLBACKS["gemini"]:
    if name in usable:
        print(f"Good: the project will use '{name}'.")
        break
else:
    flash = [n for n in usable if "flash" in n and "thinking" not in n]
    print("None of the project's preferred models are available to this key.")
    if flash:
        print(f"Closest available: {flash[0]}")
        print("Add it to FALLBACKS['gemini'] in pipeline/llm.py, at the front.")
