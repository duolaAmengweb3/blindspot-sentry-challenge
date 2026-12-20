# One hit. Wrong file.

Huan Xu · DuolaLab · Dec 20, 2026

Interactive trace explorer: https://duolaamengweb3.github.io/blindspot-sentry-challenge/

The developer asks for lowercase needle. The only exact match lives in current.md. A local ripgrep configuration admits Python files only and ignores case. It removes the right match and adds the wrong one, legacy.py. Both results contain one line. Checking the count alone cannot detect this. The synthetic fixture has an explicit exact-case contract. No production loss or usage frequency has been established.

Run python3 check.py to validate the saved data. Run python3 reproduce.py with deepagents 0.7.53 and rg 16.0.0 for the minimal case. The patch in isolate.patch is a separate local candidate. Here we simply remove RIPGREP_CONFIG_PATH for one process.

## Eight local agent runs

loop.py starts a loopback-only scripted OpenAI-compatible provider. It requests a single grep action and echoes filenames present in the returned tool message. No model intelligence is measured. OpenCode also made a separate no-tools request. Synthetic token fields in this server are placeholders and excluded from the cloud test. The complete SDK agent loops for Deep Agents and OpenHands and the Pi and OpenCode CLIs performed actual tool dispatch. No desktop or hosted applications were tested.

| Runtime | Personal settings | Clean environment |
| --- | --- | --- |
| Deep Agents 0.7.53 | legacy.py | current.md |
| OpenHands SDK + tools 1.73.1 | legacy.py | both files |
| Pi 1.10.0 | current.md | current.md |
| OpenCode 2.4.3 | current.md | current.md |

OpenHands passes -i in its grep executor. Both files are plausible for its default search. The difference does not establish a second identical bug. The paired comparison detects changed evidence. Only the fixture supplies ground truth.

For a fresh run, export F pointing at a disposable directory and PY pointing at a Python 3.12 environment with deepagents==0.7.53 and langchain-openai==1.8.11. Install openhands-sdk and openhands-tools at 1.73.1 in a venv at $F/oh, @earendil-works/pi-coding-agent@1.10.0 under $F/node_modules and opencode 2.4.3 on PATH. Use node 24 and rg 16. Run python3 loop.py deep oh pi oc. Inspect the eight per-run JSON outputs in F before replacing four.json.

## Real model run

live.py uses a constrained Codex CLI bridge with Deep Agents. The first call is given the exact desired tool JSON. Deep Agents dispatches it and the second model call receives the actual grep output. Only a leading slash and simple display formatting are normalized. The bridge projects messages instead of forwarding the entire agent context. We measured propagation under a fixed search, not independent planning or autonomous bug discovery.

Two development attempts failed validation before the complete pair. The first rejected a leading slash, the second rejected unexpected tool JSON. The saved conversation location-1797735605 contains the complete pair only. Sentry logs were off. Trace spans include synthetic tool data and actual CLI usage. Parentage is from local envelopes, selected fields from the Sentry UI are matched by unique span prefixes. The other three agents ran locally only. A rerun needs sentry-sdk==3.1.0, an authorized Codex CLI even without upload, and explicit --send plus BLINDSPOT_DSN for cloud tracing.

See upstream.md for the automated closure and reproduction materials. No upstream endorsement.
