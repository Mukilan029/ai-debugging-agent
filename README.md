# Trace

[Download Trace.exe for Windows x64](https://github.com/Mukilan029/ai-debugging-agent/releases/latest/download/Trace.exe) · [All releases](https://github.com/Mukilan029/ai-debugging-agent/releases) · [MIT license](LICENSE)

Paste a public GitHub link to run a Python project's tests, investigate failures and review a patch. Ask Trace can explain a repository, discuss pasted code or answer general questions through OpenRouter's free router.

## Windows quick start

1. Download Trace.exe from Releases. Check the SHA-256 checksum against the release before opening it. This build is unsigned. Windows may show a publisher warning.
2. Open Trace.exe. A small launcher opens the local dashboard in your default browser. No Python installation is needed. Close the launcher after your runs finish.
3. Select **Try demo** to inspect a recorded Docker run without an account or installation. For general chat, choose **Connect OpenRouter** and open **Ask Trace**. Free capacity varies. The desktop app does not switch to paid models.
4. For real pytest runs, install Docker Desktop with Linux containers and start it. Only investigate repositories you trust. Use a repository link for a baseline, or connect OpenRouter for AI-assisted repairs. Tests run locally. Selected code, report text and chat context are shared with the provider when using AI.

Local desktop evidence lives in %LOCALAPPDATA%/Trace. Each launch uses a loopback port. OpenRouter sessions are temporary. The standalone app does not host a public service. See [security notes](SECURITY.md).

## Build the Windows executable

From a clean Windows checkout with Python 3.12 in an activated virtual environment, run the following in PowerShell.

    python -m pip install -e ".[dev]" pyinstaller==6.22.3
    ./build.ps1
    Get-FileHash dist/Trace.exe -Algorithm SHA256

The desktop build bundles the local UI and Python runtime. The source license applies to original Trace code. Dependencies and benchmark material retain their own licenses.


![Dashboard and replay, recorded with a scripted provider and simulated Docker responses](docs/demo.gif)

The recording uses deterministic fixtures. Live verification and SWE-bench results are pending.

```mermaid
flowchart LR
 CLI --> Queue
 Web --> FastAPI --> Queue[SQLite queue]
 Queue --> Worker
 Worker --> GitHub --> AST
 AST --> Tools[Typed tools and LLM]
 Tools --> Docker[Disposable pytest containers]
 Docker --> Verify[Verification checks]
 Verify -->|Failure evidence| Tools
 Verify --> Evidence[SQLite and files]
 Evidence --> Web
```

## Free web mode

Open http://localhost:8000/#demo to inspect a recorded Docker replay with a scripted repair. No provider connection is needed. For live website runs, use Connect OpenRouter. Trace requests only openrouter/free with zero maximum model prices. Availability, tool support and rate limits vary. Disconnect clears the session for future requests. Running or queued jobs retain a key until processed. Revoke the key in OpenRouter to invalidate it. Never log OAuth query parameters. Server memory holds the connection for one hour. The CLI and benchmark configuration below are separate and may incur charges.

## Run from source

Use Python 3.12, Docker Desktop in Linux container mode, an OpenAI-compatible Chat Completions endpoint that returns tool calls and usage, and a model with known pricing. The dashboard and mock tests work without Docker or credentials.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
Copy-Item .env.example .env
.\.venv\Scripts\debugagent serve
```

For the locked environment use `uv sync --locked --extra dev --python 3.12` and `uv run debugagent serve`. Open [the dashboard](http://127.0.0.1:8000) or [API docs](http://127.0.0.1:8000/docs). The examples below assume the virtual environment is active. Start commands from the project root so the CLI and server use the same database.

Set `MODEL`, `OPENAI_API_KEY`, `INPUT_USD_PER_M` and `OUTPUT_USD_PER_M` in `.env`. Prices are USD per million input and output tokens. For a local provider use its API base including the version path and a dummy key if required. Restart after changing configuration. Check `docker info` before starting a real run. Use a publicly accessible repository with a working pytest suite.

```bash
debugagent fix https://github.com/OWNER/REPO/issues/42
debugagent fix --repo https://github.com/OWNER/REPO --traceback error.txt
debugagent fix --repo https://github.com/OWNER/REPO --test tests/test_cart.py::test_discount
debugagent show RUN_ID
debugagent patch RUN_ID -o fix.patch
debugagent replay RUN_ID
debugagent cancel RUN_ID
```

The web form accepts pasted tracebacks. `POST /api/runs` takes one of `{"issue":"URL"}`, `{"repo":"URL","traceback":"text"}` or `{"repo":"URL","test":"path.py::test_name"}`. GET the run list or `/api/runs/ID` for details. The `/events` suffix streams SSE with Last-Event-ID support. POST `/cancel` or `/replay`. GET `/patch` or `/report`. Use `/api/health` for basic CLI and model configuration detection and `/api/benchmarks` for experiment rows.

## Verification and storage

1. Resolve the default branch or benchmark revision. Validate and extract a bounded public archive. Rank Python definitions by traceback, keyword, symbol and import proximity. Context budgeting uses UTF-8 bytes as a conservative token estimate.
2. Prepare a Python 3.12 Linux image with pytest, coverage, Ruff, common requirements files and PEP 621 dependencies including the test extra. Reuse cached dependencies by image, platform and dependency fingerprint. Legacy setup scripts, native builds, custom test services and other lockfile formats may need unsupported setup.
3. Record the baseline. Require one failing generated test with the expected pytest failure fragment and relevant file coverage. Freeze it before repair. Prevent modification of collected tests, test paths and configuration.
4. Apply at most three exact unified diffs against clean copies. Re-run the test, three stability checks and the full suite. Previously passing tests must still pass. A supplied failing node must now pass. Compare coverage, frozen content and failure sets. A separate model review is advisory.
5. Return VERIFIED_FIX, REPAIR_UNSUCCESSFUL, REGRESSION_INTRODUCED, INVALID_REPRODUCTION, UNREPRODUCED, FLAKY, ENVIRONMENT_ERROR, BUDGET_EXCEEDED or CANCELLED. Only VERIFIED_FIX enables patch download. The single-prompt comparator uses GENERATED for an unevaluated candidate.

SQLite migrations run automatically. The worker lock allows one consumer. Interrupted runs become environment errors on the next startup. See `.debugagent/artifacts/RUN_ID/` for evidence produced before termination, including the patch, test, logs, coverage, metadata, checks, hash-indexed files, events, usage and report. Logs are bounded. Replay requires a retained image and matching limits. It reconstructs the pinned source and checks saved artifact hashes. The database and artifact location can be moved with `DEBUGAGENT_HOME`.

Read the [threat model](docs/threat-model.md) before using unfamiliar code. Dependency preparation has network access. Tests run offline under UID 65534 with a read-only repository and root filesystem. Defaults are two CPUs, 2 GB, 128 processes, five minutes per Docker command, 20 minutes per run, 100k tokens and USD 2. The model call budget uses conservative input estimates and reserves up to 2,400 output tokens per call. Provider usage determines reported cost. See `.env.example` for settings.

## Tests and demo

```powershell
python -m pytest -q
ruff check src tests
ruff format --check src tests
$env:DOCKER_TEST="1"
python -m pytest tests/test_agent.py -k docker
```

The optional Docker test assumes Linux cgroup v2 and default limits. To test the paid workflow, use the [demo project](demo/README.md) as a separate public repository, open a bug report there and set `LIVE_ISSUE` to its URL. Run `python -m pytest -k test_live`. The five real defects and one already-correct scenario are described in the demo README. Run `python docs/capture.py` with Edge, Playwright and Pillow installed to refresh the simulated demo.

Optional MCP uses `pip install -e ".[mcp]"` and `debugagent mcp RUN_ID` over stdio. It creates disposable scratch space from a verified run. The nine investigation tools share the Python permission checks. One frozen reproduction and one scratch patch are allowed per session. This adapter cannot issue a badge.

## Benchmark protocol

[The manifest](benchmarks/tasks.json) includes only task IDs, repository names, issue descriptions and base commits from the [SWE-bench Lite test split](https://huggingface.co/datasets/princeton-nlp/SWE-bench_Lite). The first 25 task IDs in lexical order across seaborn, Flask, Requests, Pylint and pytest were selected before generation. These are candidate pytest projects. Per-revision Python 3.12 and dependency compatibility remains untested. Retain setup failures in the denominator.

Set `BENCHMARK_USD` explicitly to at least twice the task count times `MAX_COST`. At default limits this reserves a maximum planned USD 100 for 50 runs. Start with a one-task pilot and its smaller budget. Each command is a separate experiment, so archive prior predictions and database before repeating. Keep model, prices, settings and pinned manifest fixed across both arms.

```bash
debugagent benchmark --dataset swe-bench-lite --limit 25
```

The single arm generates one patch from bounded context. The full agent uses the same initial revision, issue and model, with iterative testing. The command produces separate prediction files under `benchmarks/`. Keep reference material out of agent workspaces. In a separate [official evaluation harness](https://www.swebench.com/SWE-bench/guides/evaluation/) environment run the following with paths adjusted to the prediction files.

```bash
python -m swebench.harness.run_evaluation --dataset_name princeton-nlp/SWE-bench_Lite --predictions_path benchmarks/single.jsonl --max_workers 1 --run_id trace_single
python -m swebench.harness.run_evaluation --dataset_name princeton-nlp/SWE-bench_Lite --predictions_path benchmarks/agent.jsonl --max_workers 1 --run_id trace_agent
```

Return to the Trace environment. Use the two official summary JSON files for this same experiment in the indicated order.

```bash
python benchmarks/import_results.py SINGLE_REPORT.json AGENT_REPORT.json
debugagent benchmark --results benchmarks/results.json
```

| Measure | Single prompt | Agent |
| --- | --- | --- |
| Planned tasks | 25 | 25 |
| Independently resolved | Pending | Pending |
| Internal verification | N/A | Pending |
| Verified but unresolved | N/A | Pending |
| Mean cost / seconds | Pending | Pending |
| Environment failures | Pending | Pending |

The dashboard groups latest runs by task and arm. Internal verification and independently resolved rates are separate. This subset is not a leaderboard score. Only publish résumé metrics after inspecting the official outcomes and retaining all selected tasks.

## UI assets

The local UI uses Jinja2, HTMX 2.0.4 and compiled Tailwind CSS 3.4.17. Rebuild Tailwind using the v3 CLI with `--content "./src/debugagent/web/*.{html,js}"` and the base and utilities directives. See [HTMX license](https://github.com/bigskysoftware/htmx/blob/v2.0.4/LICENSE) and [Tailwind license](https://github.com/tailwindlabs/tailwindcss/blob/v3.4.17/LICENSE).

