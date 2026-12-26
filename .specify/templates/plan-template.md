---
scoped_verification: true
api:
  confirmed: null
  needed: null
  mock: null
  real_ready: null
  base_url: ""
  readiness_source: ""
  openapi: []
---
# Implementation Plan: [FEATURE]

**Branch**: `[###-feature-name]` | **Date**: [DATE] | **Spec**: [link]

**Input**: Feature specification from `/specs/[###-feature-name]/spec.md`

## Summary

[Primary requirement and intended technical approach.]

## Technical Context

**Language/Version**: [From target repository]

**Primary Dependencies**: [Relevant existing dependencies]

**Testing**: [List targeted checks per task and justify any broad checks needed early. Separate independently reusable commands and their inputs. Plan full regression across the requirement at final verification, reusing current evidence and covering remaining integration gaps.]

**Constraints**: [Relevant constraints or unresolved questions]

## Constitution Check

[Confirm applicable principles in `.specify/memory/constitution.md`; list unresolved items.]

## Project Structure

### Documentation (this feature)

```text
specs/[feature]/
├── spec.md
├── plan.md
└── tasks.md
```

### Source Code (target repository)

```text
[Only relevant existing paths in the configured repository]
```

**Structure Decision**: [Repository alias and reason for the selected code location]

## API and Mock Readiness

- **OpenAPI**: [Use `alias:repository/relative/openapi/path` entries in YAML `api.openapi`; cite the source file(s) in this plan.]
- **Interface readiness**: [Record the user's explicit readiness statement and source. Do not infer availability.]
- **Base URL**: [User-provided URL, or leave empty while unavailable.]
- **Mock plan**: [Whether a temporary mock is needed, its scope, and cleanup task if used.]

## Risk and verification

[Use the highest task risk for the overall plan. Explain the affected callers, existing behavior to preserve and how to check it. For a light task, combine the plan and review in one user decision and omit unused narrative sections. Keep the required metadata.]

## Execution Plan

[Summarize task order, dependencies, manual model-choice questions, mock/API strategy, and test scope. Ask the user to specify the execution entry, model, and optional reasoning level before model execution; record the actual reply with `flow.py select-model`. Do not prefill an answer or choose a model for the user. Detailed tasks, model answers and live status remain in `tasks.md`.]

## Complexity Tracking

| Decision or exception | Reason | User confirmation needed |
|---|---|---|
| [None or a specific item] | [Reason] | [Yes/No] |
