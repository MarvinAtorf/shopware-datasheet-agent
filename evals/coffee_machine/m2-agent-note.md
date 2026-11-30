# M2 agent note

Cursor's mistakes on milestone M2, and how long the milestone took.
This is not the extraction-model review. That belongs in M6.

## Duration

Times are Europe/Berlin on 2026-11-30.

- 18:57 — M2 requested (plan first, then wait).
- 19:03 — plan approved, implementation started.
- 19:12:20 — commit `9c47533`.
- 19:18 — `scripts/m2_verify.py` exited 0 for the three sample PDFs.
  The run itself took 15 seconds. Two earlier runs the same evening
  returned HTTP 401 because the API key was invalid.

From the request to a successful extraction: about 21 minutes.
From approval to the commit: 9 minutes. The live check passed
about 6 minutes after the commit.

## Where Cursor was wrong

The BSH sheet `TP553G07` was filed and described as a Bosch EQ500.
The filename is `bosch_eq500_tp553g07.pdf`. The same Bosch label is in
`evals/coffee_machine/sources.md` and in the PDF decision in `SPEC.md`.
The PDF text contains "Siemens" and does not contain "Bosch".
The extraction returned manufacturer Siemens, with a quote from the
sheet. Cursor kept calling the file a Bosch datasheet in the result
summary after that output was already visible.

The EQ500 name and the BSH host were treated as proof of the Bosch
brand. The sheet itself was not checked.
