# ADR 001 — Documentation layout and incremental API specification

**Status:** Accepted (M0) · **Date:** 2026-12-02

## Context

`AGENTS.md`, `README.md` and the technical design reference `docs/PRODUCT_REQUIREMENTS.md`,
`docs/TECHNICAL_DESIGN.md`, `docs/IMPLEMENTATION_PLAN.md` and `docs/API_SPECIFICATION.yaml`.
The delivered package instead had `requirements.md`, `TECHNICAL_DESIGN.md` and
`IMPLEMENTATION_PLAN.md` at the repository root, and **no `API_SPECIFICATION.yaml`**.
M0 requires a contract-drift test "against the checked-in spec".

## Decision

1. Move the documents to the paths every other document already references:
   `requirements.md` → `docs/PRODUCT_REQUIREMENTS.md` (content unchanged; it is PRD v0.4),
   `TECHNICAL_DESIGN.md` and `IMPLEMENTATION_PLAN.md` → `docs/`.
2. Create `docs/API_SPECIFICATION.yaml` containing only the surface implemented so far
   (M0: `/health/live`, `/health/ready`). Each milestone adds its endpoints to the spec in
   the same change as the implementation. The planned P0 endpoint list (PRD §8.5) is recorded
   in the spec's description so the intended surface is not lost.
3. The drift test (`backend/tests/test_openapi_contract.py`) compares runtime FastAPI OpenAPI
   `paths` and `components.schemas` with the spec, ignoring human-readable `title`, `summary`
   and `description` fields. Any endpoint or schema present in one and not the other fails.

## Consequences

- Contract-first design of future endpoints happens in the milestone that implements them,
  rather than being reverse-engineered from a missing proposal.
- Because the spec only lists implemented operations, the test is exact (bidirectional) and
  cannot silently pass on unimplemented endpoints.
- If a complete proposed specification is later supplied, it should replace this file and
  the drift test should be relaxed to "runtime ⊆ spec, exact match for implemented operations"
  with a recorded ADR.
