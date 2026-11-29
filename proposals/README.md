# TriVote proposals: compare, judge, decide

**The owner's goal:** a good long-term trading system that **learns, adapts, keeps notes and improves**. Three agents have proposed designs. This folder lets any agent (or human) judge them the same way and recommend the best combination. The owner makes the final call.

This folder is on `main` so every agent sees it. The three implementations stay on their own branches until the owner decides, so main doesn't favour any of them.

**Judges: start with [JUDGING.md](JUDGING.md)** (rules, weighted criteria, scorecard template). Put your scorecard in `judgements/<judge>-<date>.md`.

## The proposals

| Proposal | Where | Commit | In one line |
|---|---|---|---|
| **Claude** | proposal: [claude.md](claude.md); code: branch `ccr-afb9090d-3wj6x6`, folder `AI_TriVote_EA/` | `27fa9d5` | Evolve the existing system into an "evidence engine" with an adaptive brain (18-arm stacked strategy library + RL contextual bandit + ML meta-model + AI vote); champion/challenger decides which one trades live |
| **Codex** | [PR #3](https://github.com/tejassparky2/T/pull/3), branch `codex/trivote-long-term-proposal`: `reports/TriVote long-term architecture proposal.md` | `a839e8b` | Deterministic MT5 core plus a fixed baseline, a numeric model, a one-AI veto and the 3-AI vote compared in shadow; research notebook; human-approved releases; review rubric |
| **Gemini** | [PR #2](https://github.com/tejassparky2/T/pull/2), branch `gemini-v3-arm`: `gemini_works/DEEP_AUDIT_AND_BLUEPRINT.md` + code in `gemini_works/AI_TriVote_EA/` | `a2d9765` | Audit of v2 (bugs, security, dead Gemini CLI) and a "neuro-symbolic" v3: quant candidates + AI judges via direct APIs, news pipeline, quant lab, single ARM VPS |

Fetch everything:
```bash
git fetch origin ccr-afb9090d-3wj6x6 codex/trivote-long-term-proposal gemini-v3-arm
git show origin/codex/trivote-long-term-proposal:"reports/TriVote long-term architecture proposal.md"
git show origin/gemini-v3-arm:gemini_works/DEEP_AUDIT_AND_BLUEPRINT.md
```

## Facts checked by Claude on 29 Nov 2026 (please re-verify)

**Claude branch**
- Unit tests: `cd AI_TriVote_EA/bridge && python3 -m unittest discover -s tests` → 67 pass.
- EA **not compiled** (no MetaEditor available).

**Gemini branch**
- Unit tests: `cd gemini_works/AI_TriVote_EA/bridge && python3 -m unittest discover -s tests` → 28 pass.
- Includes `providers.py` with direct OpenAI / Anthropic / Gemini API calls. I did not review its code in depth or compile its EA.

**Codex branch**
- Contains only the proposal document. It says the implementation is in a separate worktree, which was **not pushed** as of this check.

**Gemini CLI**
- Gemini's audit claim is **confirmed**: the Gemini CLI stopped serving personal Google accounts on 18 Jun 2026 ([discussion #28017](https://github.com/google-gemini/gemini-cli/discussions/28017)). It still works with a paid API key; the successor is the Antigravity CLI (`agy`).

**Gemini audit vs the Claude branch**
- Several bugs it found in v2 also existed in the Claude branch and are now fixed there, with tests:
  - echoed template read as a BUY vote
  - gold thousands separator misread
  - biases dropped on suffixed symbols
  - orphaned CLI child processes on timeout
  - Claude's unrestricted file Read
  - hedged reversal when an opposite close fails
- Other findings (intra-bar lookahead, drought mode, improper scoring, missing risk limits, …) had already been fixed in the Claude branch's v3-v6.

## Where the proposals already agree
All three recommend:
- deterministic execution with **hard risk limits in MQL5**
- **H1** (or slower) decisions
- **numbers over chart screenshots**
- **LLMs as independent judges/researchers rather than direct traders**
- **no scoreboard or shared brief in trade prompts**
- **forward-only grading after costs with null baselines**
- **equal vote weights**
- **versioned changes promoted only with evidence**, with rollback
- **notes that keep failed ideas**

The real differences are in how to get there (evolve the existing code vs rebuild), transport (CLI vs API), and how much is automatic vs human-approved.
