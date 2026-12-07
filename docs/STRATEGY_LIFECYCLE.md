# Strategy lifecycle: research, challenge, promotion

The project maintains an explicit lifecycle for every immutable strategy
version. Existing strategy source files remain the source of truth; research
tools may create new versions, compare them, and recommend a research champion
change, but they do not silently rewrite an existing strategy implementation.

## Lifecycle

1. **Incumbent** — the currently accepted research version, identified by
   strategy ID, version, configuration hash and source revision.
2. **Hypothesis / challenger** — a new immutable candidate created by a
   bounded research process. Each revision receives a new version and config
   hash; all attempts, including failed ones, are logged.
3. **Development and validation** — the candidate builder may use only
   research/validation data. The critic sees allowlisted aggregate metrics,
   not prompts, rationale, raw trades or hidden holdout results.
4. **Paired walk-forward comparison** — incumbent and challenger run on the
   same instruments, closed bars, non-overlapping OOS windows, execution
   assumptions and risk rules. No fold is used to tune the candidate that is
   scored on that fold.
5. **Sustained-outperformance gate** — the challenger must outperform the
   incumbent over a predeclared consecutive OOS period, with enough trades,
   a positive one-sided 95% lower confidence bound on paired fold expectancy
   differences, and no material drawdown degradation.
6. **Research champion promotion** — a passing candidate may be marked as the
   new research champion. The previous version is retained and can be
   restored; versions are never overwritten.
7. **Independent holdout and approval** — promotion does not authorize live
   trading. A frozen candidate requires an untouched, one-shot sealed holdout
   evaluation and explicit approval before any separate deployment process.
8. **Prospective Shadow / Paper observation** — only after the relevant
   selection and risk gates are satisfied. Results are monitored prospectively
   and do not feed back into the same candidate's tuning dataset.

## Current promotion gate

The first implementation is `strategy_promotion.py`:

- paired incumbent/challenger metrics on identical OOS intervals;
- strictly chronological, non-overlapping fold validation;
- five consecutive passing OOS folds by default;
- at least 30 challenger trades inside that latest passing streak;
- positive challenger expectancy and positive one-sided 95% Student-t lower
  bound for paired fold expectancy deltas;
- maximum drawdown degradation limited to 1R by default;
- older failed folds do not count toward the current streak or its sample size;
- costs must be explicitly disabled under the current project policy.

The gate returns `PROMOTE_RESEARCH` or `KEEP_INCUMBENT`. It never edits
strategy source, changes a production pointer, enables execution, or treats
gross cost-neutral results as net profitability. Both `costs_complete` and
`deployment_eligible` remain false until a trustworthy executable-cost
source and the independent release process exist.

## Relationship to existing tooling

- `research_orchestrator.py`: bounded hypothesis generation/revision loop.
- `experiment_log.py` and `strategy_archive.py`: append-only attempts and
  immutable version/config archive.
- `multi_strategy_backtest.py`: identical-data backtests and chronological
  walk-forward evaluation.
- `robustness_suite.py` and `post_backtest_critic.py`: robustness diagnostics
  and results-only critic.
- `strategy_selector.py` / Stage 5: regime-aware selection among eligible
  frozen candidates; it is not itself a parameter optimizer.
- `strategy_promotion.py`: explicit incumbent-vs-challenger promotion gate.
- Stage 6 Shadow Mode: prospective observation of a frozen eligible selection.

## Important limits

A strategy that looks better only in development/validation is not promoted.
A single exceptional fold is not sufficient. Repeated OOS comparisons are
paired and use a predeclared horizon to reduce selection bias. The sealed
holdout is never used for revisions and must be consumed only once for a
frozen release candidate.

At present, historical spread, commission, slippage and financing are not
reliably complete for the target broker. Therefore this gate is a cost-neutral
research comparison only; it cannot establish that the challenger is more
profitable after execution costs or authorize live replacement.
