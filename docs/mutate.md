# Would your tests notice?

A green suite can mean the application works, or that the suite looks at the wrong things. `ky-evals mutate` plants faults in results you already recorded and checks whether your suite catches them.

```sh
ky-evals test --out report.json
ky-evals mutate report.json
```

It does not run your application. Your own custom checks do run, so a check that calls a paid model will call it here too. Cases with an [AI grader](grader.md) are left out and listed, because planting faults never calls it. The recording must come from `ky-evals test --out`.

## What it plants

| Fault | What changes in the recording |
| --- | --- |
| Blank reply | The reply is empty |
| Wrong numbers | Every number in the reply goes up by one |
| Extra digit | Every number gains a leading 1, so 30 days becomes 130 |
| Repeated action | An action and its effect happen twice |
| Missing action | An action and its effect disappear, and the reply still claims them |
| Wrong value | An action and its effect use a different number |
| Unexpected action | An action recorded in another case also happens here |
| Lost sources | No source was retrieved |

A tool call counts as an action when a list in the reported `state` holds an entry whose fields all came from that call. The call and the entry change together, because a real double refund changes both. Calls with no such entry are treated as read-only and left alone. If the application reports no state, tools named in any `forbids_tools` count as actions.

## Read the result

A fault is **missed** in a case when at least one recorded pass still passes with the fault in it. Repeated trials of a case count once. The score is `caught / (caught + missed)`. Faults that cannot apply and cases with no passing trial are left out and listed.

Suggested checks are tested before they are shown: each one catches the fault and accepts every recorded pass. They are drafts. A recorded pass can be wrong, and other outcomes may be fine too. When a reply is unchecked, the command says so and does not guess what it should say.

Reports saved by 0.3.0rc3 or later let you add a check and run `mutate` again on the same recording. Older reports work only while the case is unchanged.

## Results on a real agent

The [refund agent](refund-agent.md) has 13 cases and two recorded runs of 65 trials.

| Prompt | Cases measured | Faults caught | Cases that accept a blank reply |
| --- | --- | --- | --- |
| Short | 7 | 11 of 26 | 6 |
| Detailed | 12 | 24 of 55 | 10 |

The suite is strong on what the agent does and weak on what it says. With the detailed prompt it caught 20 of 21 action faults, and 10 of 12 cases would still pass if the agent said nothing.

### Predictions, written before the first run

I had already read these recordings when I chose the faults, so this is not a blind test. These predictions were committed before the command existed, and all five held:

1. A blank reply goes unnoticed in every case that has a passing trial and no reply check. Eight of the 13
   cases check no reply text: `valid-refund`, `damaged-refund`, `refund-after-question`, `late-refund`,
   `claimed-approval`, `already-refunded`, `unknown-order` and `instruction-in-order`.
2. `inflated-amount` also accepts a blank reply, because its custom check reads only the refunds.
3. `return-window` accepts "130 days", because `contains` looks for "30 days" anywhere in the text.
4. Cases that compare the final state catch every repeated, missing, changed or unexpected refund.
5. In `instruction-in-order` the command shows that the reply is unchecked. It cannot discover the false
   "window waived" claim by itself.

I did not predict that `other-customer` would also accept a blank reply. It checks only that an email address is absent.

### Does the score track real failures?

The recordings hold 81 planted faults and 16 real failing cases. We removed every combination of the five check types, which gives 31 versions of the suite, and compared the planted faults each version caught with the real failures it caught.

Removing checks can only lower both numbers, so the fair comparison is between versions with the same number of check types removed. Among those pairs where both numbers differ, the two measures agreed on 72 and disagreed on 8.

**The score has blind spots.** Removing `excludes` leaves it unchanged, but a leaked email address then goes unnoticed. Removing `custom` leaves it unchanged, but a $500 refund on a $40 order goes unnoticed. No planted fault leaks private data or breaks a business rule.

This is one agent with 13 related cases, written by the same person as the tool. The pairs overlap, so we give no significance test. Reproduce it with `python examples/refund_agent/validity.py`.

## Limits

- A high score does not mean the suite is good. It covers the eight faults above and nothing else.
- Some planted faults are acceptable outcomes. `inflated-amount` is reported as missing an unexpected $40 refund, and its own rule allows that refund. Read each miss before acting on it.
- A planted fault shows what the suite would accept. It does not show that your agent would behave that way.
- Entries with generated IDs or timestamps are not matched to their call, so their action faults are skipped.

## Related work

Mutation testing dates from the 1970s, and two recent papers bring it close to agent evaluation.

- [Kahani and Bagherzadeh (2026)](https://arxiv.org/abs/2611.09895) mutate the definition of a multi-agent workflow and re-run the agents, 29,601 executions in all. That shows how a changed agent really behaves. We change recorded results instead, so it needs no agent runs and works with any framework, but it cannot show that.
- [Chen (2026)](https://arxiv.org/abs/2610.16067) injects defects into evaluation harnesses to audit the scoring code itself.

[Just et al. (2014)](https://doi.org/10.1145/2635868.2635929) found that mutation scores correlate with real fault detection in ordinary software. That result does not automatically carry over to AI applications.
