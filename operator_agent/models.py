"""The phone to the AI models. Which one answers is a setting, never a change in the agents.

OPERATOR_MODEL=scripted    no AI: fixed rules in brain_scripted.py. Free. For tests and for checking the machinery.
OPERATOR_MODEL=claude-cli  the Claude Code program on the laptop, signed in with a subscription.
OPERATOR_MODEL=openai      any service with the OpenAI chat shape: MODEL_BASE_URL and MODEL_API_KEY.
MODEL_SMALL and MODEL_LARGE name the two sizes. The claude-cli call is adapted from Week 2's harness/models.py.
"""
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.request

PRICES = {"small": (1.0, 5.0), "large": (3.0, 15.0)}   # USD per million tokens, only an ESTIMATE when no cost is given


class ModelError(Exception):
    """The model could not be reached, or the subscription limit is reached. The same question later may work."""


class BadAnswer(ModelError):
    """An answer came, but it is cut off, broken or incomplete. It counts as a failure, also when the call "succeeded"."""


LIMIT = re.compile(r"(usage|session|weekly|5-hour|rate).{0,20}limit|limit (reached|will reset)|hit your .{0,20}limit", re.I)
FINISHED = (None, "", "end_turn", "stop_sequence", "stop")      # any other reason, for example max_tokens or length: cut off


def complete(answer, agent):
    missing = [k for k in agent.get("needs") or [] if k not in answer]
    if missing:
        raise BadAnswer(f"these fields are missing: {', '.join(missing)}")
    return answer


def provider():
    return os.environ.get("OPERATOR_MODEL", "scripted")


def name(size):
    default = {"claude-cli": {"small": "haiku", "large": "sonnet"}}.get(provider(), {})
    return os.environ.get(f"MODEL_{size.upper()}") or default.get(size, size)


def ask(agent, pack, attempt_note=""):
    """One question to one agent's model. Returns (answer as dict, usage). Broken JSON is asked again once."""
    start, usage = time.monotonic(), {"model": "scripted", "tokens_in": 0, "tokens_out": 0, "usd": 0.0}
    if provider() == "scripted":
        from operator_agent import brain_scripted
        answer = brain_scripted.answer(agent["id"], pack, attempt_note)
        usage.update(tokens_in=(len(agent["instructions"]) + len(pack.text)) // 4, tokens_out=len(json.dumps(answer)) // 4)
        usage["seconds"] = time.monotonic() - start
        return answer, usage
    last = None
    for _ in range(3):
        fix = "\n\n".join(x for x in (attempt_note, f"Your last answer could not be used: {str(last)[:300]}. Answer again: the complete JSON object, in fewer words." if isinstance(last, BadAnswer) else "") if x)
        user = pack.text + (f"\n\n<fix_this>\n{fix}\n</fix_this>" if fix else "")       # a retry says what was wrong, so it is not the same question again
        try:
            text, u = (_claude_cli if provider() == "claude-cli" else _openai)(agent["model"]["size"], agent["instructions"], user)
            for k in ("tokens_in", "tokens_out", "usd"):
                usage[k] += u[k]
            usage["model"] = u["model"]
            if u.get("stop") not in FINISHED:
                raise BadAnswer(f"it was cut off ({u['stop']})")
            answer = complete(parse(text), agent)
            usage["seconds"] = time.monotonic() - start
            return answer, usage
        except (ValueError, ModelError, OSError, subprocess.TimeoutExpired) as e:
            last = BadAnswer(str(e)) if isinstance(e, ValueError) else e
            if LIMIT.search(str(e)) and not isinstance(last, BadAnswer):
                break                                    # asking again at once does not help; the caller comes back later
            time.sleep(2)
    raise (BadAnswer if isinstance(last, BadAnswer) else ModelError)(f"no usable answer for {agent['id']}: {last}")


def hello():
    """A short call to each size before a long run: better to fail now than at 3 at night."""
    for size in ("small", "large"):
        start = time.monotonic()
        text, _ = (_claude_cli if provider() == "claude-cli" else _openai)(size, "Answer with one JSON object only.", 'Answer exactly: {"ok": true}')
        parse(text)
        print(f"AI check: {name(size)} answers ({time.monotonic() - start:.0f} s)", flush=True)


def parse(text):
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    start, end = t.find("{"), t.rfind("}")
    if start < 0:
        raise ValueError(f"no JSON in {t[:120]!r}")
    out = json.loads(t[start:end + 1], strict=False)
    if not isinstance(out, dict):
        raise ValueError("not an object")
    return out


def _claude_cli(size, system, user):
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    cmd = [os.environ.get("CLAUDE_BIN", "claude"), "-p", "--output-format", "json", "--model", name(size),
           "--system-prompt", system, "--tools", "", "--no-session-persistence"]
    with tempfile.TemporaryDirectory() as empty:      # an empty folder: no project files leak into the call
        p = subprocess.run(cmd, input=user, capture_output=True, text=True, cwd=empty, env=env, timeout=240)
    try:
        d = json.loads(p.stdout or "{}")
    except ValueError:
        d = {}
    if p.returncode or d.get("is_error") or "result" not in d:
        raise ModelError(f"claude: {(d.get('result') or p.stderr or p.stdout)[:300]}")
    u = d.get("usage") or {}
    tin = sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    ran = list(d.get("modelUsage") or {})             # the exact versions, for example claude-sonnet-<version>, when the program names them
    ran = [m for m in ran if name(size) in m] or ran
    return d["result"], {"model": "+".join(sorted(ran)) or name(size), "tokens_in": tin, "tokens_out": int(u.get("output_tokens") or 0),
                         "usd": float(d.get("total_cost_usd") or 0), "stop": d.get("stop_reason")}


def _openai(size, system, user):
    body = json.dumps({"model": name(size), "temperature": 0, "response_format": {"type": "json_object"},
                       "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}).encode()
    req = urllib.request.Request(os.environ["MODEL_BASE_URL"].rstrip("/") + "/chat/completions", body,
                                 {"Content-Type": "application/json", "Authorization": f"Bearer {os.environ['MODEL_API_KEY']}"})
    with urllib.request.urlopen(req, timeout=240) as r:
        d = json.load(r)
    u = d.get("usage") or {}
    tin, tout = int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
    pin, pout = PRICES[size]
    usd = u.get("cost")
    return d["choices"][0]["message"]["content"], {"model": name(size), "tokens_in": tin, "tokens_out": tout, "stop": d["choices"][0].get("finish_reason"),
                                                   "usd": float(usd) if usd is not None else (tin * pin + tout * pout) / 1e6}
