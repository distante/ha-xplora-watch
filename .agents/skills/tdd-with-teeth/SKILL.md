---
name: tdd-with-teeth
description: Mandatory test-first loop for every feature, bug fix or behaviour change in this repo, proving each test has teeth (red for the right reason). Use before writing or changing code or tests, and when reporting test results.
---

# TDD with teeth

Every feature and bug fix is built test-first, and every test must be **proven to have teeth**: seen
**red for the right reason**, then green. A test never seen red for the right reason is not
evidence the code works.

## The loop

Run it per test, not per batch.

1. **Red.** Write the test and run it. Done when it fails **for the right reason** (below).
2. **Green.** Write the minimal implementation. Done when the test passes.
3. **Red again.** Break or remove the implementation of the exact behaviour the test protects. Done
   when the test fails for the right reason. If it stays green, find out which is true before going
   on: the break changed nothing (try a real break), or the test is toothless (fix the test).
4. **Green again.** Restore the implementation. Done when the test and the full suite pass.

**Guards** are tests that pass from the start: they protect existing behaviour, or were written
after the code. Step 1 cannot apply to them, so step 3 is their only proof and is mandatory.

## Red for the right reason

A red counts only when the test **reached the behaviour it is about** and failed on the assertion
that checks it. Read the failure message: it should name the bug or the missing behaviour (e.g.
"watch A got watch B's steps"), not something on the way there.

These failures are reds for the **wrong reason**. Fix the cause and run again:

- An import or collection error, a missing constant or attribute, a changed function signature.
- A failure in setup or a fixture, before the behaviour under test runs (e.g. the test account it
  needs does not exist yet).
- A timeout, when the test is not about timing.

One exception: when the test's subject **is** a thing existing (a new account, setting or entity),
"it does not exist yet" is the right reason. A test that only *uses* that thing still needs its own
right-reason red once the thing exists.

## Breaking the implementation (step 3)

- Break the specific behaviour the test claims to protect, not something nearby.
- Confirm the break really changes behaviour. A break that is a no-op proves nothing either way.
- Prefer reverting to the pre-change code (e.g. `git stash` or `git checkout <base> -- <file>`) over
  hand-made breaks when that code exists; it is the most honest "implementation gone".

## Reporting teeth

Report per test: the test, how it was broken, and the failure message it gave. A summary like
"all red, then all green" hides which tests never reached their behaviour.

## Harnesses in this repo

- **Integration Python**: `python3 -m pytest tests/xplora_watch -o addopts=""` for fast loops;
  `scripts/test` for the full run.
- **Lovelace card JS**: `scripts/test-card` (vitest + jsdom).
- **Browser end-to-end**: `npx playwright test <spec> --retries=0`. Retries off, so a flaky pass
  cannot hide a missing red.
