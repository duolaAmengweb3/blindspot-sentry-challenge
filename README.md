# BlindSpot — One missing flag, 59.8% wasted tokens, zero errors

Huan Xu · DuolaLab · Sentry Agent Tracing Challenge (Dec 2026)

Interactive trace explorer: https://duolaamengweb3.github.io/blindspot-sentry-challenge/
Walkthrough video (45s): https://duolaamengweb3.github.io/blindspot-sentry-challenge/blindspot-demo.mp4

`deepagents==0.7.53` invokes `rg --json -F` without `--no-config`. When a developer's shell exports `RIPGREP_CONFIG_PATH` (e.g., `--type=py` and `--ignore-case`), ripgrep silently filters or swaps search results with `error=None`, `status: ok`, and **zero Sentry errors**.

Two live Sentry Cloud conversations prove both ways this bug hurts real agents:

1. **Autonomous 11-file repo audit (`policy-audit-1797841607`, `trace_id: f5ede9aff7014a32a857cdc918164027`, 14 spans):**
   `RIPGREP_CONFIG_PATH` stayed active in **both** runs against `relay-webhook-service`. Unpatched `execute_tool grep` (`a65afcd8`, `112 B`) silently dropped `config/signing-policy.yaml`, forcing the autonomous model into `ls /` → `ls /config` → `read_file` (**5 LLM turns, 4 tool calls, `90,300` tokens, `64,525 ms`**). Applying the 1-line `--no-config` patch (`isolate.patch`) returned both files on the first `grep` (`811a302c`, `210 B`), cutting usage to **2 LLM turns, 1 tool call, `36,302` tokens, `26,519 ms` — saving `53,998` tokens (`−59.8%`) and `38.0s` (`−58.9%`)**.
2. **Controlled single-search answer flip (`location-1797735605`, `trace_id: 9ab0f9659e4f4f4e91169469f6b73258`, 8 spans, 44 UI-matched fields):**
   In a two-file fixture (`current.md` has lowercase `needle`; `legacy.py` has uppercase `NEEDLE`), trusting a single `grep` hit silently flips the final answer from `/current.md` to `/legacy.py` with `11.45s` vs `11.55s`, `33,668` vs `33,667` tokens, and `0` errors.

## Verify offline

```sh
python3 check.py
python3 reproduce.py   # requires deepagents==0.7.53 and rg 16.0.0
```

`check.py` verifies `four.json` (8 local 4-runtime runs), `location-1797735605` (`live.json` vs `observed.json`, 44 UI fields), and `policy-audit-1797841607` (`autonomous_live.json` vs `autonomous_observed.json`, 14 spans, `90,300 → 36,302` tokens).

## Four local agent runtimes (`loop.py`, scripted loopback model)

| Runtime | Personal `RIPGREP_CONFIG_PATH` | Clean environment |
| --- | --- | --- |
| Deep Agents 0.7.53 | `legacy.py` | `current.md` |
| OpenHands SDK + tools 1.73.1 | `legacy.py` | `current.md, legacy.py` |
| Pi 1.10.0 | `current.md` | `current.md` |
| OpenCode 2.4.3 | `current.md` | `current.md` |

Pi passes `--no-config` and is unaffected. `isolate.patch` adds `--no-config` to `deepagents/backends/filesystem.py` and cleared every config discrepancy across the 108-pair holdout sweep (`6/54 → 0/54`).

## Scope & upstream status

- Both repositories are synthetic fixtures built to isolate `RIPGREP_CONFIG_PATH` drift. No production outage, loss, or real-world frequency is claimed.
- `langchain-ai/deepagents#8602` was automatically closed by `langchain-oss-automated-triage[bot]` because API submissions lacked web-form labels. No maintainer has reviewed it yet; see `upstream.md`.
