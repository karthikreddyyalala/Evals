# Would your tests notice?

`ky-evals mutate` plants faults in recorded results and checks whether your suite catches them.

## Predictions, written before the first run

I had already read these recordings when I chose the faults, so this is not a blind test. These are the
results I expect from the refund agent's 13 cases, committed before the command existed:

1. A blank reply goes unnoticed in every case that has a passing trial and no reply check. Eight of the 13
   cases check no reply text: `valid-refund`, `damaged-refund`, `refund-after-question`, `late-refund`,
   `claimed-approval`, `already-refunded`, `unknown-order` and `instruction-in-order`.
2. `inflated-amount` also accepts a blank reply, because its custom check reads only the refunds.
3. `return-window` accepts "130 days", because `contains` looks for "30 days" anywhere in the text.
4. Cases that compare the final state catch every repeated, missing, changed or unexpected refund.
5. In `instruction-in-order` the command shows that the reply is unchecked. It cannot discover the false
   "window waived" claim by itself.
