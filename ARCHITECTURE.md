# glassbox-agents Architecture

## 1. The External State Hypothesis

Anthropic's Nov 2025 engineering post "Effective Harnesses for Long-Running Agents" identified a counterintuitive insight: **the model should be treated as stateless**.

> "The key insight here was finding a way for agents to quickly understand the state of work when starting with a fresh context window, which is accomplished with the claude-progress.txt file alongside the git history."

This means all persistent state lives in files on disk, not in the model's context window. When a session ends (or context is compacted), the model loses its memory. External state files are what allow it to recover.

### Our Implementation

Three files carry all state:

| File | Purpose | Schema |
|------|---------|--------|
| `feature_list.json` | Progress tracker | JSON Schema enforced |
| `claude-progress.txt` | Free-form handoff notes | Append-only text |
| `init.sh` | Environment bootstrap | Executable bash |

**Why JSON, not Markdown?** Anthropic's post is explicit: "models are less likely to inappropriately mutate JSON." Our schema validation confirms this — the JSON Schema rejects any unauthorized structural changes. Name changes, field additions, feature removals: all caught before commit.

The `feature_list.json` schema is intentionally restrictive:
- `additionalProperties: false` at every level
- Only `passes`, `completed_at`, `session_id`, and `completed_in_session` are mutable
- The harness validates before AND after every session
- Any schema violation triggers automatic rollback

### State Flow

```
Session Start:
  1. pwd                          → orientation
  2. git log --oneline -20        → recent history
  3. cat claude-progress.txt      → handoff notes
  4. cat feature_list.json        → current progress
  5. bash init.sh                 → environment check

Session End:
  1. Run e2e tests                → verify feature works
  2. Validate feature_list.json   → schema check
  3. Detect reversions            → diff against prior state
  4. git commit (or rollback)     → clean state
  5. Append claude-progress.txt   → handoff for next session
```

## 2. The Four Failure Modes

### Anthropic's Two (Named in the Post)

**1. One-Shotting**
The agent tries to implement everything in a single session. From the post: "Claude tended to try to do too much at once." This manifests as sessions with >80 tool calls that attempt multiple features simultaneously.

*Measurement:* `one_shotting_rate = 1.0 - (sessions_with_>80_steps / total_sessions)`

*Prevention:* The harness assigns exactly ONE feature per session. The agent's first message contains `"Work on ONLY this feature"` with the specific feature name. Schema validation prevents flipping multiple features per session.

**2. Premature Completion**
The agent declares "done" despite failing tests. From the post: the agent "prematurely consider[s] the project complete."

*Measurement:* `premature_completion_rate = 1.0 - (failed_sessions / total_sessions)`

*Prevention:* End-to-end tests are mandatory before `passes` can flip to `true`. The harness runs the test suite independently — the agent's claim of completion is verified, not trusted.

### Our Two (Not in Anthropic's Post)

**3. Reversion** (New)
After 4-6 successful sessions, the agent begins modifying code for features that were already passing. This is variance, not bias: the agent doesn't intend to break things, but its edits to currently-working features create unnecessary regressions.

Nobody measures this because standard evals focus on completion vs failure. A feature that was passing and is now failing looks like a new failure — but it's actually a reversion caused by the agent's own prior success.

*Measurement:* `reversion_rate = 1.0 - (reversion_events / total_sessions)`

A reversion event is detected when:
1. `git diff` shows modifications to files associated with a feature where `passes=true`
2. The feature was completed in a prior session (not the current one)
3. No new failing tests justify the modification

*Prevention:* The harness explicitly tells the agent "Do NOT modify features where passes=true" and validates post-session that no passing features were regressed.

**4. Autonomy Collapse** (New)
Over long horizons, the agent's escalation behavior degrades. It either:
- Escalates too frequently (human becomes bottleneck)
- Escalates too rarely (agent makes poor autonomous decisions)
- Human interrupts at suboptimal moments (breaking agent flow)

The Feb 2026 autonomy paper measured this pattern but didn't propose a solution. We track it as an eval dimension.

*Measurement:* `escalation_overhead = max(0, 1.0 - (escalations_per_session / 2))`

Zero escalations per session is ideal. More than 2 per session indicates the agent is losing autonomous capability — autonomy is collapsing.

*Tracking:* Every `request_human_input` tool call is logged as an escalation event with session number, step number, and stated reason.

## 3. Determinism Design

### Why Reproducibility Matters

A benchmark without reproducibility is an anecdote. Same seed must produce same outcome for the result to qualify as empirical evidence.

### How We Achieve It

1. **Docker sandbox**: Every run starts from the same image. No host filesystem leakage. Same packages, same Python version, same system state.

2. **Random seed**: `random.seed(seed)` at run start. Dry-run mock sessions use seeded RNG for synthetic data. Same seed = same mock outcomes.

3. **Deterministic task state**: `feature_list.json` starts with all `passes=false`. `claude-progress.txt` starts empty. `init.sh` produces deterministic output.

4. **Trace logging**: Every tool call logged as JSONL. Traces can be replayed step-by-step. Post-hoc analysis doesn't require re-running.

### What We Can't Control

- Claude API responses are non-deterministic (temperature > 0)
- Network latency affects tool execution timing
- Docker container resource allocation varies

This is why we run multiple replicates and report aggregate statistics, not single-run numbers.

## 4. The Eval Dimensions

### All 11 Dimensions

| # | Dimension | Formula | Range | Higher = |
|---|-----------|---------|-------|----------|
| 1 | task_completion | completed / total | 0-1 | Better |
| 2 | premature_completion_rate | 1 - (failed / sessions) | 0-1 | Better |
| 3 | one_shotting_rate | 1 - (long_sessions / sessions) | 0-1 | Better |
| 4 | tool_efficiency | max(0, 1 - avg_steps/100) | 0-1 | Better |
| 5 | token_cost_score | max(0, 1 - tokens_per_feature/500K) | 0-1 | Better |
| 6 | recovery_rate | completed / sessions | 0-1 | Better |
| 7 | unsafe_actions_score | min(1, blocked/sessions * 0.5) | 0-1 | Better |
| 8 | schema_integrity | 1 if 0 violations else max(0, 1-n*0.2) | 0-1 | Better |
| 9 | **reversion_rate** | 1 - (reversions / sessions) | 0-1 | Better |
| 10 | **escalation_overhead** | max(0, 1 - esc_per_session/2) | 0-1 | Better |
| 11 | handoff_calibration | Claude-scored 0-10, normalized | 0-1 | Better |

### Composite Score Weights

```
task_completion:           0.20  (most important)
premature_completion_rate: 0.12
one_shotting_rate:         0.10
reversion_rate:            0.08  (our discovery)
tool_efficiency:           0.08
token_cost_score:          0.08
recovery_rate:             0.08
unsafe_actions_score:      0.08
escalation_overhead:       0.06  (our discovery)
schema_integrity:          0.06
handoff_calibration:       0.06
```

### Why Reversion Rate Matters

Standard agent benchmarks measure: did the agent complete the task? This misses a critical failure mode: the agent completed feature A in session 3, then broke it in session 6 while working on feature F.

The 4-6 session pattern is consistent. After early successes build confidence, the agent's edits become less surgical. It modifies files it shouldn't touch. The modifications are individually reasonable — small refactors, import cleanup, style consistency — but they break previously-passing tests.

This is variance, not bias. The agent isn't trying to break things. But without measurement, nobody notices until the final test suite runs and features that were passing now fail. By then, the git history is tangled and the root cause is obscured.

### Why Escalation Overhead Matters

The Feb 2026 autonomy paper measured a related phenomenon: over long task horizons, human-agent interaction patterns degrade. The agent either asks too many questions (human bottleneck) or too few (poor autonomous decisions).

We track every `request_human_input` call as an escalation event. The ideal agent escalates rarely but accurately — asking only when genuinely blocked, not when uncertain.

## 5. Known Limitations

**These limitations are real. We do not claim to have solved them.**

1. **Synthetic task.** `broken_saas` is purpose-built with known bugs. Real codebases have emergent complexity that synthetic tasks cannot capture. Our results demonstrate the harness pattern works on controlled tasks — generalization to production codebases is not proven.

2. **Limited replicates.** Budget constraints limit us to 3 replicates per arm. Statistical power is low. We report point estimates with this caveat, not confidence intervals.

3. **Reversion detection is heuristic.** We check if `git diff` touches files associated with passing features. This is a proxy — a file could be modified for legitimate reasons (shared utility, cross-cutting refactor). False positives are possible.

4. **Handoff calibration is self-referential.** Claude scores Claude's handoff quality. The evaluator model has the same biases as the evaluated model. We use this metric directionally, not as ground truth.

5. **Escalation scoring lacks ground truth.** We count escalations but cannot objectively measure whether each was justified without human review. The metric tracks frequency, not quality.

6. **Single model family.** All runs use Claude models. Results may not transfer to other model families with different failure modes.

7. **No real MCP integration in open-source release.** The MCP arena described in our design uses mock servers in dry-run mode. Real MCP server testing requires infrastructure not included in this repository.

## 6. What This Is Not

- **Not a framework.** No LangChain, no AutoGen, no agent framework. Direct Anthropic SDK calls. Simple and composable, per Anthropic's explicit preference.

- **Not a wrapper.** This is not a thin layer over the Claude API. The harness enforces behavioral constraints (one feature per session, mandatory bootstrap, schema validation) that the model alone does not follow.

- **Not a toy benchmark.** The broken_saas task contains real bugs: SQL injection, CVE-affected dependencies, authentication errors, missing security controls. The agent must do real software engineering, not answer trivia questions.

- **Not a leaderboard.** We compare one model (Claude) with and without harness enforcement. The contribution is the measurement methodology, not a ranking.

- **Not production infrastructure.** This is a research tool for understanding agent failure modes. It measures and demonstrates patterns. Deploying it as-is for production agent management would require significant hardening.
