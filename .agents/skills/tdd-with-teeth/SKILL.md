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
4. **Green again.** Restore the implementation (see "Restore to what you had" below; never a blind
   `git checkout HEAD`). Done when the test and the full suite pass.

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
- Prefer reverting to the pre-change code (e.g. `git checkout <base> -- <file>`) over hand-made breaks
  when that code exists; it is the most honest "implementation gone". Take the snapshot below first.

### Restore to what you had, never blindly to HEAD

After the break you must get back the exact code you had before it. HEAD is often NOT that code:
it is missing every change you have not committed yet. Restoring to HEAD throws those changes away
without any warning.

`<base>` is the commit before your change (e.g. the output of `git merge-base HEAD origin/main`).
Replace `<base>` and `<file>` with real values before you run a command; the shell rejects them
as-is.

**Option A (default): take a snapshot before you break anything.**

```bash
git diff HEAD --stat > "${TMPDIR:-/tmp}/before-break.txt"     # 1. save what is changed right now
SNAP=$(git stash create); SNAP=${SNAP:-HEAD}; echo "$SNAP"     # 2. snapshot; write the printed id down
git checkout <base> -- <file>                                  # 3. break
```

Stop here. Run the test and read the red. Only then go on:

```bash
git checkout "$SNAP" -- <file>                                 # 4. restore the file from the snapshot
git diff "$SNAP" -- <file>                                     # 5. must print nothing
git diff HEAD --stat | diff - "${TMPDIR:-/tmp}/before-break.txt"   # 6. must print nothing
```

- `git stash create` saves your uncommitted changes as a snapshot and prints its id. It does not
  change your files. When nothing is uncommitted it prints nothing, so `${SNAP:-HEAD}` falls back
  to HEAD, which is then the same as what you had.
- If your shell forgets variables between commands, type the printed id in place of `"$SNAP"`. If
  you lost the id, stop; do not use HEAD.
- Take a new snapshot before every break. Never reuse one from an earlier test: it would undo the
  work you did since.
- Restore every file you broke from that snapshot, and run step 5 for each of them.
- If the file does not exist in `<base>` (it is new in your change), step 3 fails: break it by hand
  instead. Step 4 still restores it, as long as it was added with `git add`.
- The snapshot skips files never added with `git add`. Break and restore such a file by hand.
- Step 4 also stages the file (`git status` shows `M ` instead of ` M`). This is harmless; leave it.

**Option B: commit first**, only if you are allowed to commit now; otherwise use Option A. Commit
all uncommitted changes to the files you will break. Then HEAD is what you had, and
`git checkout HEAD -- <file>` restores it safely. Run steps 1 and 6 anyway, and for step 5 use
`git diff HEAD -- <file>`.

**Always check.** Steps 5 and 6 must print nothing. If not, stop and fix it before you go on. Use
`git diff HEAD`, not plain `git diff`: step 4 stages the file, so plain `git diff` would stop
showing it even when nothing was lost.

**Don't:**

- Don't use plain `git stash` to break. It also stashes your new tests, so you no longer run the
  test you meant to prove.
- Don't restore to HEAD (`git checkout HEAD -- <file>`) while that file has uncommitted changes.

## Reporting teeth

Report per test: the test, how it was broken, and the failure message it gave. A summary like
"all red, then all green" hides which tests never reached their behaviour.

## Harnesses in this repo

- **Integration Python**: `python3 -m pytest tests/xplora_watch -o addopts=""` for fast loops;
  `scripts/test` for the full run.
- **Lovelace card JS**: `scripts/test-card` (vitest + jsdom).
- **Browser end-to-end**: `npx playwright test <spec> --retries=0`. Retries off, so a flaky pass
  cannot hide a missing red.
