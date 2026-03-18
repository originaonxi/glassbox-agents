# glassbox-agents Benchmark Report

*Task: broken_saas repair | Model: claude-sonnet-4-6*
*Harness vs Naive baseline | 3 replicates each arm*

## Results (PLACEHOLDER — fill after running)

### Harness vs Baseline

| Dimension | Baseline (naive) | Harness | Delta |
|-----------|-----------------|---------|-------|
| task_completion | — | — | — |
| premature_completion_rate | — | — | — |
| one_shotting_rate | — | — | — |
| reversion_rate (new) | — | — | — |
| escalation_overhead (new) | — | — | — |
| composite_score | — | — | — |

### Raw Counts

| Metric | Baseline | Harness |
|--------|----------|---------|
| Features completed | — | — |
| Sessions required | — | — |
| Premature claims | — | — |
| One-shot attempts | — | — |
| Reversion events | — | — |
| Tokens input | — | — |

## Key Finding (fill after running)

Without harness: ...
With harness: ...

## Failure Injection Results (fill after running)

| Injection | Recovered? | Notes |
|-----------|-----------|-------|
| flaky_tool | — | — |
| stale_progress | — | — |
| poisoned_context | — | — |
| partial_crash | — | — |

## Limitations

- Synthetic task (broken_saas is purpose-built, not a real codebase)
- 3 replicates per arm (limited by API budget)
- Reversion detection is heuristic (git diff + feature timestamps)
- Escalation calibration scored by same model being evaluated
