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
3. **Red again.** First back up every file you will break (B1 in "Breaking the implementation"
   below). Then break or remove the implementation of the exact behaviour the test protects. Done
   when the test fails for the right reason. If it stays green, find out which is true before going
   on: the break changed nothing (try a real break), or the test is toothless (fix the test).
4. **Green again.** Restore the implementation from your backup (B3 below; never from HEAD). Done
   when the test and the full suite pass.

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
- Prefer putting back the pre-change code over a hand-made break when that code exists; it is the
  most honest "implementation gone". If that gives a wrong-reason red (e.g. an import error because
  the old file lacks a name the test needs), break by hand instead.

### Back up, break, restore from the backup

After the break you must get back the exact code you had. **Never restore from HEAD**
(`git checkout HEAD -- <file>`): HEAD is missing every change you have not committed, and git
throws those changes away without a warning. Restore from a backup copy instead.

Run these from the repo root. Replace `<file>` (path from the repo root) and `<base>` (the commit
before your change, e.g. the output of `git merge-base HEAD origin/main`) with real values. Each
line sets `D` itself, so it works even if your shell forgets variables between commands.

```bash
# B1. back up. Must print "backup ok"; if it prints STOP, do not break anything.
D="$(git rev-parse --git-dir)/before-break"; test ! -e "$D/<file>" && mkdir -p "$D/$(dirname <file>)" && cp -p <file> "$D/<file>" && echo "backup ok" || echo "STOP: no backup made"

# B2. break: put back the old code, or edit the file by hand.
git show <base>:<file> > <file>
```

Now run the test and read the red. Only then:

```bash
# B3. restore: moves the backup back over the file. Must print "restored ok".
D="$(git rev-parse --git-dir)/before-break"; mv -f "$D/<file>" <file> && echo "restored ok"
```

- Do B1 for **every** file before you break it, and B3 for every file afterwards.
- B1 prints STOP if a backup of that file already exists: an earlier restore was not finished. Run
  B3 for that file first, then B1 again.
- If the file is new in your change, it is not in `<base>`: B2 fails and leaves the file empty.
  Your backup is safe; break it by hand instead.
- If B3 does not print "restored ok", stop and fix it before you go on.
- If other agents share this worktree, don't break files here: they would run their tests against
  your broken code. Work in your own worktree.
- This works for every kind of file: committed, staged, new, or never added to git. It does not
  touch what you have staged.

**Don't** use `git stash` to break: it also stashes your new tests, so you no longer run the test
you meant to prove.

## Reporting teeth

Report per test: the test, how it was broken, and the failure message it gave. A summary like
"all red, then all green" hides which tests never reached their behaviour.

## Harnesses in this repo

- **Integration Python**: `python3 -m pytest tests/xplora_watch -o addopts=""` for fast loops;
  `scripts/test` for the full run.
- **Lovelace card JS**: `scripts/test-card` (vitest + jsdom).
- **Browser end-to-end**: `npx playwright test <spec> --retries=0`. Retries off, so a flaky pass
  cannot hide a missing red.
