# Repository architecture audit — 2026-12-08

## Scope and baseline

- Repository: `pewuns/trading-agent`
- Audited branch: `main`
- Audited commit: `274beb71b1edaa54c045e0d66fb6777a774fc6db`
- Python runtime in CI: 3.11
- Repository tree: 227 entries, 61 Python files (including tests and scripts).
- Main orchestration module: `agent.py`, approximately 4,376 lines / 200 KB.
- No strategy source files were changed as part of this audit.

## Test and CI baseline

The latest main push workflow at audit time is run **48045373396** and completed successfully.

- Workflow: `.github/workflows/tests.yml`
- Command: `python -m unittest discover -s tests -v`
- Result: **407 tests passed** in approximately 8.4 seconds.
- Dependencies installed from `requirements.txt`.
- CI currently has no separate lint, type-check, import-graph, or packaging job.
- The CI test suite imports `backtest`, `agent`, `walk_forward`, and the major research modules.

## Dependencies

Current `requirements.txt` contains six pinned runtime packages:

- requests==2.31.0
- pytz==2024.1
- numpy==1.26.4
- beautifulsoup4==4.12.3
- pandas==2.2.2
- matplotlib==3.9.0

There is no `pyproject.toml`, `requirements-dev.txt`, or `requirements-research.txt` at the audited commit. CI uses unittest; pytest is not the configured test runner. Optional imports in `agent.py` include pandas, signal_engine and matplotlib-related modules, so the exact required/optional dependency boundary should be made explicit before splitting requirements.

## Import audit and backtest.py

The suspected broken import in `backtest.py` is **not reproducible on the audited main commit**:

- `from backtest_engine import simulate_trade, chronological_walk_forward_splits` resolves.
- `from walk_forward import summarize_r_multiples` resolves; the function exists in `walk_forward.py`.
- `import agent as tb` resolves and is explicitly covered by `BacktestCompatibilityTests.test_legacy_backtest_imports_production_agent_adapter`.
- `tests/test_walk_forward.py` also exercises the backtest walk-forward integration.

No speculative import rewrite is warranted. During refactoring, preserve the compatibility API until downstream scripts and tests are migrated.

## Architecture findings

`agent.py` currently imports and coordinates data sources, indicators/scoring, signal logic, strategy scoring, AI provider routing, API usage/rate-limit controls, notifications, and persistence. It contains approximately 4,376 lines and is the primary modularization risk.

Existing extracted modules already provide useful boundaries: `data_sources.py`, `data_request_controls.py`, `api_usage.py`, `provider_controls.py`, `provider_router.py`, `signal_engine.py`, `market_intelligence.py`, `support_resistance.py`, `modes.py`, `shadow_mode.py`, and the research/backtest modules. Refactoring should reuse these modules and avoid duplicating logic.

## Runtime paths and persistence findings

The workflow restores and saves only the encrypted files `.runtime-state.enc` and `.runtime-state.mac`. It decrypts a tar archive into the repository working directory and currently archives a long, explicit list of root-level paths. This protects the cache at rest and avoids plaintext state artifacts, but path ownership is distributed between:

1. file constants in `agent.py`,
2. independent relative paths in `modes.py` and other modules,
3. the explicit tar path list in `.github/workflows/agent.yml`,
4. `.gitignore`.

Concrete gaps to resolve:

- `modes.py` writes `shadow_trades.jsonl` and `live_trades.jsonl`; neither appears in the encrypted tar path list.
- `modes.py` writes `backtest_results.json`; this is not in the encrypted runtime tar list and needs classification as a report/artifact rather than mutable runtime state.
- The repository tree contains root-level runtime/cache-looking files such as `shadow_trades.jsonl`, `cryptocompare_cache.json`, `twelvedata_cache.json`, `daily_scores_cache.json`, `chart_ai_state.json`, and `data_fetch_errors_summary.jsonl`. Some are bootstrap/tracked data, while others are mutable runtime outputs. They must be classified before moving; do not blindly move or delete tracked files.
- `data_fetch_errors_summary.jsonl` is not present in the workflow tar list, unlike several other error/near-miss logs.
- Shadow Mode has two distinct meanings in this repository: legacy `AGENT_MODE=shadow` within `agent.py`, and the isolated research ledger in `shadow_mode.py`. Their state must not be conflated.

The next state migration should introduce one explicit path registry and a backwards-compatible migration from existing root-level paths. The encrypted archive must continue to be the only persisted Actions cache payload. Never upload plaintext runtime state as artifacts.

## Reports and artifacts

The tree contains multiple root-level `walk_forward_reports*` directories, including Dukascopy, M15 selector, multi-strategy, portfolio, S/R and robustness runs. These are research outputs, not application source. Move them to a documented `reports/` or `artifacts/` namespace only after checking whether scripts and workflows depend on their current paths and whether the contents are reproducible or historical evidence.

## Licensing

The repository metadata currently reports no selected license and there is no root `LICENSE` file. MIT and Apache-2.0 have materially different terms. Do not add a license until the owner confirms the choice.

## Recommended implementation sequence

1. Establish regression coverage and inventory all state/report paths.
2. Fix persistence omissions and add a single path registry with legacy migration tests.
3. Fix any verified import/path defects; do not alter working imports without evidence.
4. Extract modules from `agent.py` incrementally, retaining behavior and public compatibility.
5. Move reports/artifacts and introduce split dependency manifests.
6. Add license only after owner selection.
7. Build execution-cost ingestion/calibration independently; keep `cost_mode=disabled`, `costs_applied=false`, and `costs_complete=false` until evidence validates completeness.
8. Add a read-only dashboard after stable data contracts are defined.

## Non-negotiable invariants

- Existing strategy source code, strategy parameters, and selector thresholds remain unchanged.
- No broker order execution or live-trading integration is introduced.
- AI Observer remains observational and cannot control the selector or mutate strategies.
- No unverified spread/slippage/commission/swap assumptions are promoted to complete costs.
- No Stage 5 rerun with `costs_complete=true` before independent cost-source validation.
