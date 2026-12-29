---
name: tdd
description: Red-green test-driven development. Use for test-first feature or bug work, or integration tests.
---

# Test-Driven Development

TDD is the red → green loop. This skill is the reference that makes that loop produce tests worth keeping: what a good test is, where tests go, the anti-patterns, and the rules of the loop. Every section applies on every cycle — consult them before and during the loop, not after.

When exploring the codebase, use vocabulary from the relevant vocabulary record in test names and interfaces, and respect ADRs in the area you're touching.

## What a good test is

Tests verify behavior through public interfaces, not implementation details. Code can change entirely; tests shouldn't. A good test reads like a specification — "user can checkout with valid cart" tells you exactly what capability exists — and survives refactors because it doesn't care about internal structure.

See [tests.md](tests.md) for examples and [mocking.md](mocking.md) for mocking guidelines.

## Seams — where tests go

Use the `codebase-design` skill's **seam** definition. Tests exercise behavior through agreed seams.

**Test only at pre-agreed seams.** Before writing any test, write down the seams under test and confirm them with the user. No test is written at an unconfirmed seam. You can't test everything, and agreeing the seams up front puts testing effort on the critical paths and complex logic instead of every edge case.

A spec or ticket that already records agreed seams counts as that confirmation. Read it, use those seams, and leave the user alone.

When nothing has settled them, ask: "What's the public interface, and which seams should we test?" Give each proposed seam a one-line note on what it catches and what it misses. If the user may not know those terms, add: "In other words, what should callers use, and which entry points should tests exercise?"

## Anti-patterns

- **Implementation-coupled** — mocks internal collaborators, tests private methods, or verifies through a side channel (querying the database instead of using the interface). The tell: the test breaks when you refactor but behavior hasn't changed.
- **Tautological** — the assertion recomputes the expected value the way the code does (`expect(add(a, b)).toBe(a + b)`, a snapshot derived by hand the same way, a constant asserted equal to itself), so it passes by construction and can never disagree with the code. Expected values must come from an independent source of truth — a known-good literal, a worked example, the spec.
- **Horizontal slicing** — writing all tests first, then all implementation. Bulk tests verify _imagined_ behavior: you test the _shape_ of things rather than user-facing behavior, the tests go insensitive to real changes, and you commit to test structure before understanding the implementation. Work in **vertical slices** instead — one test → one implementation → repeat, each test a **tracer bullet** that responds to what the last cycle taught you.

## Rules of the loop

- **Red before green.** Write the failing test first, then only enough code to pass it. Don't anticipate future tests or add speculative features.
- **One slice at a time.** One seam, one test, one minimal implementation per cycle.
- **Heavy tests are the exception to red first.** At a seam only a [heavy test](../implement/SKILL.md#loop) reaches, write the test in its cycle and run it when the whole task is done or nearly done.
- **Refactoring is not part of the loop.** It belongs to the review stage after the loop, not the red → green implementation cycle.
