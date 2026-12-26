"""Live (real network) API error checks. Uses no inference quota:
a 401 and a 404 are rejected by Groq before any completion runs.
Never prints or logs any key value."""
import os
import sys

import tool_agent

results = []

# --- Live 401: deliberately invalid key (a fake value, not a real credential)
os.environ["GROQ_API_KEY"] = "gsk_invalid_key_for_live_401_check_only"
try:
    tool_agent.GroqClient(os.environ["GROQ_API_KEY"]).chat("s", "u")
    results.append("LIVE 401: FAIL - no error raised")
except tool_agent.GroqUnauthorizedError as exc:
    results.append(f"LIVE 401: OK - {exc}")
except Exception as exc:  # noqa: BLE001
    results.append(f"LIVE 401: FAIL - {type(exc).__name__}: {exc}")
finally:
    os.environ.pop("GROQ_API_KEY", None)

# --- Live 404: real key from .env (read by the program, never printed) with
# a model name that does not exist.
os.environ["GROQ_MODEL"] = "definitely-not-a-real-model-xyz"
api_key = tool_agent.load_api_key()
if not api_key:
    results.append("LIVE 404: SKIP - no key configured in .env")
else:
    try:
        tool_agent.GroqClient(api_key).chat("s", "u")
        results.append("LIVE 404: FAIL - no error raised")
    except Exception as exc:  # noqa: BLE001
        message = str(exc)
        if "404" in message:
            results.append(f"LIVE 404: OK - {message.splitlines()[0][:160]}")
        else:
            results.append(f"LIVE 404: FAIL - {type(exc).__name__}: {message[:160]}")
os.environ.pop("GROQ_MODEL", None)

for line in results:
    print(line)
sys.exit(0 if all("OK" in line or "SKIP" in line for line in results) else 1)
