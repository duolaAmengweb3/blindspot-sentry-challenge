# Human review only

The [automated response](https://github.com/langchain-ai/deepagents/issues/8602#issuecomment-7879364423) closed the API submission. No maintainer assessment. Do not repost automatically. If you choose to file manually, use the [template chooser](https://github.com/langchain-ai/deepagents/issues/new/choose) and reference #8602. Only affirm checklist items you can personally verify.

## Should FilesystemBackend.grep inherit ripgrep preferences?

I tried a case-sensitive search for `needle` in Deep Agents 0.7.53. current.md contains `needle` and legacy.py contains `NEEDLE`. With `--type=py` and `--ignore-case` in RIPGREP_CONFIG_PATH, I get only legacy.py. With the variable unset, I get only current.md. Both runs return one hit. Adding `--no-config` locally keeps the result consistent. Should the backend inherit these preferences or follow the explicit search options?

Python 3.12, macOS arm64, ripgrep 16.0.0. No exception. See reproduce.py and minimal.txt. Both outputs report truncated=False.
