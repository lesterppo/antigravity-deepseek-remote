---
name: deepseek-executor
description: Delegate bulk implementation work to the DeepSeek agent running in this remote VM, to conserve Gemini plan quota. Use when the user asks to save Gemini usage or run a task on DeepSeek.
---

# DeepSeek executor (quota-saving dispatch)

When delegating, do the minimum yourself:

1. Run exactly one shell command:
   `python3 ds_agent.py "<self-contained task with acceptance criteria>"`
   (add `--model deepseek-flash` for cheap/simple tasks).
2. Do not read the codebase first and do not re-verify line by line; the
   DeepSeek agent inspects, edits, builds and tests inside this VM and
   prints a summary with verification output.
3. Relay its summary and the `[ds-agent]` usage line to the user verbatim.
   Only intervene if it exits non-zero or reports max-steps.
