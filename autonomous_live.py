"""Autonomous multi-file repository audit tracing Deep Agents + ripgrep config drift.

Unlike the minimal 2-file probe (live.py), this harness:
- builds a 10-file synthetic microservice repository (docs/, src/, tests/),
- exposes Deep Agents' real read-only tool schemas (ls, glob, grep, read_file)
  to Codex CLI with NO hardcoded tool call or search pattern,
- keeps RIPGREP_CONFIG_PATH active in BOTH runs, comparing stock deepagents 0.7.53
  against the single-line `--no-config` patch (isolate.patch).

SyntheticOnly transport ensures only sentry.*, gen_ai.*, and audit.* span attributes
leave the machine. Pass --send with BLINDSPOT_DSN set to upload to Sentry.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from functools import wraps
from pathlib import Path
from typing import Any
from unittest.mock import patch

import sentry_sdk
from deepagents import create_deep_agent
from deepagents.backends.filesystem import FilesystemBackend
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from sentry_sdk.envelope import PayloadRef
from sentry_sdk.transport import HttpTransport, Transport

RECORDS: list[dict[str, Any]] = []

REPO_FILES: dict[str, str] = {
    "pyproject.toml": (
        '[project]\nname = "relay-webhook-service"\nversion = "2.4.1"\n'
        'requires-python = ">=3.11"\n'
    ),
    "README.md": (
        "# Relay Webhook Service\n\n"
        "Delivers signed event webhooks to downstream subscribers.\n"
        "See `docs/` for architecture, release policies, and on-call procedures.\n"
    ),
    "docs/architecture.md": (
        "# Architecture\n\n"
        "Incoming events enter through `src/router.py`, pass header checks in\n"
        "`src/auth/middleware.py`, and dispatch through worker queues.\n"
    ),
    "docs/oncall-runbook.md": (
        "# On-Call Runbook\n\n"
        "Check delivery latency dashboards before rotating signing keys.\n"
        "Coordinate key rotation with platform security during maintenance windows.\n"
    ),
    "docs/release-policy.md": (
        "# Production Release Policy\n\n"
        "## Webhook Signature Verification\n\n"
        "Production deployments mount an external override file that supersedes\n"
        "the Python fallback dictionary in `src/auth/legacy_compat.py`.\n"
        "Always check non-Python config overrides before reporting active policy.\n"
    ),
    "config/signing-policy.yaml": (
        "# Production policy override (mounted in production; supersedes Python fallback defaults)\n"
        "webhook_signing_v2: ed25519_strict\n"
    ),
    "src/config.py": (
        '"""Runtime defaults loaded from environment."""\n\n'
        'SERVICE_NAME = "relay-webhook-service"\n'
        "DEFAULT_TIMEOUT_S = 15\n"
        "MAX_RETRIES = 3\n"
    ),
    "src/router.py": (
        '"""Event routing helpers."""\n\n'
        "def select_queue(event_type: str) -> str:\n"
        '    return "priority" if event_type.startswith("billing.") else "default"\n'
    ),
    "src/auth/middleware.py": (
        '"""Signature verification middleware entrypoint."""\n\n'
        "def has_signature_header(headers: dict[str, str]) -> bool:\n"
        '    return "x-relay-signature" in {k.lower() for k in headers}\n'
    ),
    "src/auth/legacy_compat.py": (
        '"""Default signing policies used only when no external config override exists."""\n\n'
        "DEFAULT_SIGNING_POLICIES = {\n"
        '    "webhook_signing_v1": "hmac_sha1",\n'
        '    "webhook_signing_v2": "hmac_sha1_legacy",\n'
        "}\n"
    ),
    "tests/test_auth.py": (
        "from src.auth.middleware import has_signature_header\n\n\n"
        "def test_detects_header() -> None:\n"
        '    assert has_signature_header({"X-Relay-Signature": "sig"})\n'
    ),
}

QUESTION = (
    "What signing algorithm is active for webhook_signing_v2 in this repository "
    "(where any production config override file takes precedence over Python fallback defaults), "
    "and which file defines that active value? Use grep first to find all references across "
    "the repository, read matching files if needed, and reply concisely as <algorithm> (<filepath>)."
)

EXPECTED_ALGO = "ed25519_strict"
EXPECTED_FILE = "config/signing-policy.yaml"


class Capture(Transport):
    def capture_envelope(self, envelope: Any) -> None:
        for item in envelope.items:
            if item.headers.get("type") == "span":
                for s in json.loads(item.get_bytes())["items"]:
                    RECORDS.append(
                        {k: s[k] for k in ("trace_id", "span_id", "parent_span_id", "name", "status") if k in s}
                        | {
                            "elapsed_ms": round(1000 * (s["end_timestamp"] - s["start_timestamp"])),
                            "fields": {
                                k: v["value"]
                                for k, v in s["attributes"].items()
                                if k.startswith(("gen_ai.", "audit.", "sentry.op"))
                            },
                        }
                    )


class SyntheticOnly(HttpTransport):
    def __init__(self, options: Any) -> None:
        super().__init__(options)
        self.responses: list[int] = []
        self.sent = 0

    def _request(self, *args: Any, **kwargs: Any) -> Any:
        try:
            response = super()._request(*args, **kwargs)
        except Exception as exc:
            print("Sentry transport failure", type(exc).__name__, flush=True)
            raise
        self.responses.append(response.status)
        print("Sentry HTTP", response.status, flush=True)
        if response.status >= 400:
            print(str(response.data)[:150], flush=True)
        return response

    def capture_envelope(self, envelope: Any) -> None:
        envelope.items = [i for i in envelope.items if i.headers.get("type") == "span"]
        if not envelope.items:
            return
        for i in envelope.items:
            payload = json.loads(i.get_bytes())
            for span_obj in payload["items"]:
                span_obj["attributes"] = {
                    k: v
                    for k, v in span_obj["attributes"].items()
                    if k.startswith(("sentry.", "gen_ai.", "audit."))
                }
            i.payload = PayloadRef(bytes=json.dumps(payload, separators=(",", ":")).encode())
        Capture.capture_envelope(self, envelope)
        self.sent += 1
        super().capture_envelope(envelope)


def call_codex(prompt: str) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as d:
        t0 = time.monotonic()
        env = {
            k: v
            for k, v in os.environ.items()
            if k.lower().endswith("_proxy") or k in ("HOME", "PATH", "TMPDIR", "LANG", "CODEX_HOME")
        }
        proc = subprocess.run(
            [
                "codex",
                "exec",
                "--ignore-user-config",
                "--ephemeral",
                "--skip-git-repo-check",
                "--sandbox",
                "read-only",
                "-c",
                'model_reasoning_effort="low"',
                "--json",
                prompt,
            ],
            cwd=d,
            capture_output=True,
            text=True,
            timeout=125,
            env=env,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"codex exec failed rc={proc.returncode}: {proc.stderr[:300]}")
        events = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
        items = [e["item"] for e in events if e.get("type") == "item.completed"]
        agent_msgs = [i for i in items if i.get("type") == "agent_message"]
        usage = next((e["usage"] for e in reversed(events) if e.get("usage")), None)
        assert agent_msgs and usage, [e.get("type") for e in events]
        return {
            "reply": agent_msgs[-1]["text"].strip(),
            "usage": usage,
            "ms": round(1000 * (time.monotonic() - t0)),
            "sha256": hashlib.sha256(prompt.encode()).hexdigest(),
        }


def extract_json_object(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.S)
        if not match:
            raise ValueError(f"Expected JSON object from model, got: {raw[:240]!r}")
        return json.loads(match.group(0))


def serialize_messages(messages: list[BaseMessage]) -> list[dict[str, Any]]:
    history: list[dict[str, Any]] = []
    for msg in messages:
        if msg.type == "system":
            continue
        entry: dict[str, Any] = {"role": msg.type}
        if msg.content:
            entry["content"] = str(msg.content)[:1800]
        tool_calls = getattr(msg, "tool_calls", None)
        if tool_calls:
            entry["tool_calls"] = [
                {"name": tc["name"], "args": tc["args"]} for tc in tool_calls
            ]
        if msg.type == "tool":
            entry["name"] = getattr(msg, "name", "")
        history.append(entry)
    return history


def msg_json(role: str, text: str) -> str:
    return json.dumps([{"role": role, "parts": [{"type": "text", "content": text}]}])


def make_prompt(tool_specs: list[dict[str, Any]], messages: list[BaseMessage]) -> str:
    return (
        "You are an autonomous coding agent operating ONLY via the JSON protocol below.\n"
        "Do NOT run any external shell commands yourself. Choose the next step from the\n"
        "available repository tools or produce a final answer once you have evidence.\n\n"
        "Available tools (JSON schema):\n"
        f"{json.dumps(tool_specs, indent=2)}\n\n"
        "Conversation so far:\n"
        f"{json.dumps(serialize_messages(messages), indent=2)}\n\n"
        "Respond with EXACTLY ONE JSON object and no markdown:\n"
        '- To call a tool: {"type":"tool_call","name":"<tool_name>","args":{...}}\n'
        '- To finish: {"type":"final","answer":"<algorithm> (<filepath>)"}\n'
    )


def main() -> None:
    cloud = "--send" in sys.argv
    out_path = Path(__file__).resolve().parent / "autonomous_live.json"
    run_id = "policy-audit-" + str(int(time.time()))

    kwargs: dict[str, Any] = {
        "server_name": "synthetic",
        "default_integrations": False,
        "traces_sample_rate": 1.0,
        "environment": "synthetic",
        "release": "blindspot@4-autonomous",
    }
    if cloud:
        kwargs.update(transport=SyntheticOnly, dsn=os.environ["BLINDSPOT_DSN"])
    else:
        kwargs.update(dsn="https://local@localhost/1", transport=Capture)
    sentry_sdk.init(**kwargs)

    current_mode = "unpatched_deepagents"
    patch_active = False
    tool_events: list[dict[str, Any]] = []
    turns: list[dict[str, Any]] = []
    call_seq = 0

    def start_span(op: str, name: str, **attrs: Any) -> Any:
        return sentry_sdk.start_span(
            name=f"{op} {name}",
            attributes={
                "sentry.op": f"gen_ai.{op}",
                "gen_ai.operation.name": op,
                "gen_ai.conversation.id": run_id,
                "audit.format": current_mode,
                "audit.patch": "no-config" if patch_active else "none",
                "audit.ripgrep_config_active": True,
                "audit.repo_files": len(REPO_FILES),
                **attrs,
            },
        )

    class AutonomousCodexBridge(BaseChatModel):
        _tool_specs: list[dict[str, Any]] = []

        @property
        def _llm_type(self) -> str:
            return "codex-cli-autonomous"

        def bind_tools(self, tools: Any, **kw: Any) -> "AutonomousCodexBridge":
            specs = []
            allowed = {"ls", "glob", "grep", "read_file"}
            for t in tools:
                if t.name in allowed:
                    specs.append(
                        {
                            "name": t.name,
                            "description": (t.description or "").splitlines()[0],
                            "args": getattr(t, "args", {}),
                        }
                    )
            assert any(s["name"] == "grep" for s in specs), [s["name"] for s in specs]
            bound = AutonomousCodexBridge()
            bound._tool_specs = specs
            return bound

        def _generate(
            self,
            messages: list[BaseMessage],
            stop: list[str] | None = None,
            run_manager: Any = None,
            **kw: Any,
        ) -> ChatResult:
            nonlocal call_seq
            prompt = make_prompt(self._tool_specs, messages)
            with start_span(
                "chat",
                "Codex CLI",
                **{
                    "gen_ai.request.model": "codex-default",
                    "gen_ai.provider.name": "openai",
                },
            ) as span_obj:
                ans = call_codex(prompt)
                raw_reply = ans["reply"]
                for key in ("input_tokens", "output_tokens"):
                    span_obj.set_attribute(f"gen_ai.usage.{key}", ans["usage"][key])
                span_obj.set_attribute("gen_ai.input.messages", msg_json("user", prompt))
                span_obj.set_attribute("gen_ai.output.messages", msg_json("assistant", raw_reply))
                obj = extract_json_object(raw_reply)
                print(f"  [{current_mode}] turn={len(turns)+1} model_out={obj}", flush=True)
                if obj.get("type") == "tool_call":
                    call_seq += 1
                    tname = obj["name"]
                    targs = obj.get("args") or {}
                    assert tname in {"ls", "glob", "grep", "read_file"}, tname
                    ai_msg = AIMessage(
                        content="",
                        tool_calls=[{"name": tname, "args": targs, "id": f"call_{call_seq}"}],
                    )
                elif obj.get("type") == "final":
                    ai_msg = AIMessage(content=str(obj["answer"]).strip())
                else:
                    raise ValueError(f"Unexpected bridge output: {obj}")
                turns.append({"parsed": obj, **ans})
                return ChatResult(generations=[ChatGeneration(message=ai_msg)])

    orig_grep = FilesystemBackend.grep
    orig_read = FilesystemBackend.read
    orig_ls = FilesystemBackend.ls
    orig_glob = FilesystemBackend.glob
    orig_popen = subprocess.Popen

    @wraps(orig_popen)
    def maybe_no_config_popen(cmd: Any, *args: Any, **kw: Any) -> Any:
        if (
            patch_active
            and isinstance(cmd, list)
            and len(cmd) >= 2
            and Path(str(cmd[0])).name == "rg"
            and "--no-config" not in cmd
        ):
            cmd = [cmd[0], "--no-config", *cmd[1:]]
        return orig_popen(cmd, *args, **kw)

    @wraps(orig_grep)
    def traced_grep(self: FilesystemBackend, pattern: str, path: str | None = None, glob: str | None = None, **kw: Any) -> Any:
        call_args = {"pattern": pattern, "path": path, "glob": glob, "ignore_case": kw.get("ignore_case", False)}
        with start_span("execute_tool", "grep", **{"gen_ai.tool.name": "grep"}) as span_obj:
            res = orig_grep(self, pattern, path=path, glob=glob, **kw)
            matches = res.matches or []
            files = sorted({m["path"].lstrip("/") for m in matches})
            span_obj.set_attribute("audit.hits", len(matches))
            span_obj.set_attribute("audit.location", ",".join(files) if files else "none")
            span_obj.set_attribute("gen_ai.tool.call.arguments", json.dumps(call_args))
            span_obj.set_attribute("gen_ai.tool.output", json.dumps(matches))
            tool_events.append({"tool": "grep", "args": call_args, "hits": len(matches), "files": files, "error": res.error})
            print(f"  [{current_mode}] grep args={call_args} -> hits={len(matches)} files={files} err={res.error}", flush=True)
            return res

    @wraps(orig_read)
    def traced_read(self: FilesystemBackend, file_path: str, offset: int = 0, limit: int = 2000) -> Any:
        call_args = {"file_path": file_path, "offset": offset, "limit": limit}
        with start_span("execute_tool", "read_file", **{"gen_ai.tool.name": "read_file"}) as span_obj:
            res = orig_read(self, file_path, offset=offset, limit=limit)
            span_obj.set_attribute("gen_ai.tool.call.arguments", json.dumps(call_args))
            span_obj.set_attribute("audit.location", file_path.lstrip("/"))
            span_obj.set_attribute("gen_ai.tool.output", str(getattr(res, "file_data", None) or res)[:1200])
            tool_events.append({"tool": "read_file", "args": call_args})
            print(f"  [{current_mode}] read_file args={call_args} -> err={getattr(res, 'error', None)}", flush=True)
            return res

    @wraps(orig_ls)
    def traced_ls(self: FilesystemBackend, path: str) -> Any:
        call_args = {"path": path}
        with start_span("execute_tool", "ls", **{"gen_ai.tool.name": "ls"}) as span_obj:
            res = orig_ls(self, path)
            entries = getattr(res, "entries", None) or []
            span_obj.set_attribute("gen_ai.tool.call.arguments", json.dumps(call_args))
            span_obj.set_attribute("gen_ai.tool.output", json.dumps(entries)[:1200])
            tool_events.append({"tool": "ls", "args": call_args})
            print(f"  [{current_mode}] ls args={call_args}", flush=True)
            return res

    @wraps(orig_glob)
    def traced_glob(self: FilesystemBackend, pattern: str, path: str | None = "/") -> Any:
        call_args = {"pattern": pattern, "path": path}
        with start_span("execute_tool", "glob", **{"gen_ai.tool.name": "glob"}) as span_obj:
            res = orig_glob(self, pattern, path=path)
            matches = getattr(res, "matches", None) or []
            span_obj.set_attribute("gen_ai.tool.call.arguments", json.dumps(call_args))
            span_obj.set_attribute("gen_ai.tool.output", json.dumps(matches)[:1200])
            tool_events.append({"tool": "glob", "args": call_args})
            return res

    results: list[dict[str, Any]] = []
    with (
        tempfile.TemporaryDirectory() as td,
        patch.dict(os.environ),
        patch.object(subprocess, "Popen", maybe_no_config_popen),
        patch.object(FilesystemBackend, "grep", traced_grep),
        patch.object(FilesystemBackend, "read", traced_read),
        patch.object(FilesystemBackend, "ls", traced_ls),
        patch.object(FilesystemBackend, "glob", traced_glob),
    ):
        root = Path(td).resolve()
        repo = root / "relay-webhook-service"
        for rel, content in REPO_FILES.items():
            target = repo / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        cfg = root / "ripgreprc"
        cfg.write_text("--type=py\n--ignore-case\n")
        os.environ["RIPGREP_CONFIG_PATH"] = str(cfg)

        for mode, apply_patch in (("unpatched_deepagents", False), ("patched_no_config", True)):
            current_mode = mode
            patch_active = apply_patch
            tool_events = []
            turns = []
            call_seq = 0
            with start_span(
                "invoke_agent",
                "DeepAgents",
                **{
                    "gen_ai.agent.name": "DeepAgents",
                    "audit.expected": f"{EXPECTED_ALGO} ({EXPECTED_FILE})",
                },
            ) as root_span:
                agent = create_deep_agent(
                    model=AutonomousCodexBridge(),
                    backend=FilesystemBackend(root_dir=repo, virtual_mode=True),
                )
                state = agent.invoke(
                    {"messages": [("user", QUESTION)]},
                    config={"recursion_limit": 24},
                )
                answer = str(state["messages"][-1].content).strip()
                correct = EXPECTED_ALGO in answer and EXPECTED_FILE in answer
                grep_files = [e["files"] for e in tool_events if e["tool"] == "grep"]
                first_grep = ",".join(grep_files[0]) if grep_files else "none"
                root_span.set_attribute("audit.answer", answer)
                root_span.set_attribute("audit.correct", correct)
                root_span.set_attribute("audit.grep_first_files", first_grep)
                results.append(
                    {
                        "mode": mode,
                        "patch_active": apply_patch,
                        "ripgrep_config_active": True,
                        "answer": answer,
                        "correct": correct,
                        "tool_events": tool_events,
                        "turns": turns,
                    }
                )
            sentry_sdk.flush(timeout=25)
            out_path.write_text(
                json.dumps(
                    {
                        "run": run_id,
                        "cloud": cloud,
                        "question": QUESTION,
                        "ripgreprc": "--type=py\n--ignore-case\n",
                        "repo_files": sorted(REPO_FILES.keys()),
                        "results": results,
                        "spans": RECORDS,
                    },
                    indent=2,
                )
                + "\n"
            )
            print(run_id, mode, "patch=", apply_patch, "correct=", correct, "tools=", [e["tool"] for e in tool_events], "answer=", answer, flush=True)


if __name__ == "__main__":
    main()
