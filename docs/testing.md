# How we test Evals

A tool that approves releases must not approve a bad one by mistake. So we attacked it, checked it on random input, and planted bugs in its own code. All three found something.

| Method | What it found |
| --- | --- |
| Hostile replies, tools and checks | Several ways excluded text could slip through, and a custom check that could make later trials of a failing case pass |
| Random input against independent definitions | In a one-off run of 20,000 random replies, excluded text slipped through 1,799 times on the old code and never after the fix. The test in the repository tries 4,000 and stops at the first failure |
| Bugs planted in our own code | Our tests caught 75% of them. A broken repeat-reliability limit would have gone unnoticed |

## Attack it

[`tests/test_hostile.py`](../tests/test_hostile.py) covers replies and applications that try to mislead a check, on purpose or by accident.

- **Escaped text.** An application replied with `{"note": "password \"hunter2\""}`. JSON writes the quotes with backslashes, so a check that excluded `password "hunter2"` did not find it and passed. Structured replies are now searched field by field, and JSON inside a sentence, a code fence or another field is decoded first.
- **Invisible characters.** A zero-width space inside a word, or an accent stored as a separate character, had the same effect.
- **A check that edits its own case.** A custom check could empty the expectations it was given, and later trials then passed. It now gets a copy.
- **A cancelled request.** It ended the whole run with a stack trace. It is now one failed trial.
- **A changed working folder.** If the application moved to another folder, the report was saved there without a word.

- **A stored block.** Our first fix for wrapped errors added a new false pass: an application that raised an old "tool stopped" error again was marked as passing. A review caught it before release. The planted bugs below had not.

We ran these attacks on the released versions. 0.3.0rc2, 0.3.0rc3 and 0.3.0rc4 all have the first five problems.

## Check it on random input

[`tests/test_properties.py`](../tests/test_properties.py) states rules that must always hold and tries thousands of seeded random inputs. Each expected value is computed another way:

- Any text inside a reply is found by `contains` and `excludes`.
- The chance of passing *k* times in a row equals the share of all *k*-sized subsets of the trials in which every trial passed. The test lists the subsets.
- Cohen's kappa, recall and reciprocal rank match their textbook definitions.
- A planted fault never changes the recording it came from.

## Plant bugs in our own code

[`ky-evals mutate`](mutate.md) damages an application's recorded results to see whether your suite notices. [`scripts/mutation_test.py`](../scripts/mutation_test.py) does the same to us. It changes one thing at a time in the six modules that decide a release, such as `<` to `<=`, `and` to `or`, or a deleted line, and runs the tests that cover them.

| Module | First run | Now |
| --- | ---: | ---: |
| `suite` | 473 of 610 | 615 of 639 |
| `grader` | 62 of 113 | 106 of 113 |
| `trace` | 28 of 31 | 31 of 31 |
| `mutate` | 157 of 241 | 221 of 241 |
| `metrics` | 47 of 47 | 47 of 47 |
| `calibration` | 83 of 86 | 85 of 86 |
| **All** | **850 of 1,128 (75%)** | **1,105 of 1,157 (96%)** |

The code changed between the runs, so the totals differ slightly. The first run already included the new hostile tests.

We read the 52 bugs that are still missed. We found none that lets a failing release pass. Most change nothing a user would see, such as cutting an error message at 301 characters instead of 300, or skip cleanup when the run ends.

To repeat it, which takes about four minutes on a 15-core laptop:

```sh
python scripts/mutation_test.py
```

## What this does not show

- A caught bug means some test failed. It does not mean the test checks the right thing.
- The script knows a few kinds of small bug. It cannot plant a missing feature or a wrong idea, which is why it did not reveal the stored block above.
- We wrote the new tests after reading the list of missed bugs, so 96% describes these bugs and is not an estimate for others.
- Six modules are covered. The advisor, Studio and model connections have ordinary tests only.
- None of this shows that Evals helps people build better applications. That needs [people who did not build it](planner-study.md).
