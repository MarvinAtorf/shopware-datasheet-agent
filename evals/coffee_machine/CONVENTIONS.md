# Labelling conventions – coffee_machine

These rules define the ground truth for gold labels. They are fixed
before labelling starts and apply to every document in the gold set.
If a case is not covered, add a rule here first, then label.

## General
- One product per document. If a document covers several models and
  does not name the target variant, `target_variant` stays the variant
  named in `sources.md`, the gold `model_name` stays that variant, and
  `model_name` is listed in `uncertain_fields` with the reason
  `document covers several models; target variant is not stated in the document`.
  The field is excluded from scoring.
- Gold values are stated in the schema unit (see
  `schemas/coffee_machine.yaml`). Int fields are rounded half up.
- A value that the document does not state is `null`. Never infer a
  value from other fields, from the product category, or from
  general knowledge.
- A field that cannot be decided from the document goes into
  `uncertain_fields` with a one-line reason. It is excluded from
  scoring.
- Only the document counts. Manufacturer websites, shop pages, or
  other datasheets are not used to fill gaps.
- Gold drafts were labelled by Claude Opus 5.5 (effort: high) from
  the PDF, then checked by a human. `labelled_by` is
  `Claude Opus 5.5 (high), draft` while `reviewed` is false, and
  `Claude Opus 5.5 (high), human-reviewed` once `reviewed` is true.
- A brand shown only as a logo image, not in the text layer, is
  still recorded as the manufacturer. The field is listed in
  `uncertain_fields` with the reason `logo only`.
- An unlabelled weight in the technical data (for example
  "Gewicht ca. 9,8 kg" or "Weight: 8.1 kg") is the device weight.
- A model range (for example "ECAM29X.6Y - 29X.8Y") uses the first
  named pattern as `model_name`, and `model_name` is listed in
  `uncertain_fields`.

## Fields
- `power_watts`: rated power / connection rating as printed. If a
  range is given (e.g. "1450–1500 W"), use the upper value and add
  the field to `uncertain_fields`.
- `water_tank_liters`: removable water tank capacity. A fixed water
  connection without tank is `null`.
- `has_grinder`: `true` if a built-in grinder is stated. `false`
  only if the document states the machine has no grinder (e.g.
  ground coffee or capsules only). Otherwise `null`.
- `pump_pressure_bar`: pump pressure as printed (usually maximum
  pressure). Not stated → `null`.
- `width_mm`, `height_mm`, `depth_mm`: dimensions of the device,
  never of the packaging. Use the axis order given by the document's
  label (e.g. "W x H x D"). If the document gives three numbers
  without an axis order, add all three fields to `uncertain_fields`.
  If several device dimensions are given (e.g. with and without milk
  container), use the base device as delivered without accessories.
- `weight_kg`: net weight of the device, never gross or packed
  weight. An unlabelled weight in the technical data is this
  weight.
- `manufacturer`: brand name as printed on the document (e.g.
  "JURA", "Siemens"), not the legal company name and not the parent
  company (e.g. "JURA Elektroapparate AG", "BSH"). A logo-only brand
  is recorded and marked uncertain with the reason `logo only`.
- `model_name`: the model code exactly as printed, without the
  manufacturer name (e.g. "EP2230/10", "TP553G07", "X90"). Series
  or marketing names are not part of the gold value. A model range
  uses the first named pattern, and the field is uncertain. If the
  document covers several models and does not state the target
  variant, `model_name` is uncertain with the reason
  `document covers several models; target variant is not stated in the document`.
- `description`: generated text. Not scored against gold.

## Known limitation
The few-shot example is a De'Longhi ESAM 3000.B. Gold document
delonghi_ecam29x is the same brand. The haiku-fewshot arm sees
"De'Longhi" in its example. The impact is small because the brand is
also printed in the ECAM manual. The example is not replaced.

## Comparison rules for scoring
- Strings: compared after NFKC, apostrophe normalisation (`’` and
  `‘` to `'`), whitespace collapse and casefold.
- Numbers: within ±2 % of the gold value.
- Booleans: exact.
- `null` in gold: only `null` in the prediction counts as correct.

## Decisions log
Record every new rule with date and the document that triggered it.

- 2026-11-30 – `model_name` without manufacturer: Philips EP2230/10
  was extracted as "Philips Series 2200 EP2230/10".
- 2026-11-30 – Device dimensions only: BSH sheets list device and
  packed dimensions next to each other (Siemens TP553G07).
- 2026-11-30 – Missing values stay `null`: Yunio X90 states no pump
  pressure.
- 2026-12-01 – Logo-only brand: bosch_tie20301 and siemens_tk60001
  show the brand only as a logo. Record it and mark `manufacturer`
  uncertain with reason `logo only`.
- 2026-12-01 – Unlabelled weight is the device weight: jura_e8,
  "Gewicht ca. 9,8 kg".
- 2026-12-01 – Model range uses the first named pattern:
  delonghi_ecam29x, "ECAM29X.6Y - 29X.8Y". `model_name` is uncertain.
- 2026-12-01 – Apostrophes fold before string comparison:
  delonghi_ecam29x, "De’Longhi".
- 2026-12-01 – Brand, not the legal company name: first live run,
  jura_e8 and jura_a9. Every arm returned "JURA Elektroapparate AG"
  because the prompt said only "Manufacturer". The extraction field
  description now asks for the brand as printed, not the legal
  company name. The examples in that description are Miele and Krups,
  which are not gold answers.
- 2026-12-01 – Few-shot brand overlap, kept: the example
  delonghi_esam3000b is De'Longhi ESAM 3000.B, and gold document
  delonghi_ecam29x is the same brand. The example is not replaced.
  The haiku-fewshot arm sees "De'Longhi"; the ECAM manual also
  prints the brand, so the impact is small.
- 2026-12-01 – Several models in one document: first live run,
  jura_e8 ("E8/E80/E800") and jura_a9 ("A9/A900"). The target variant
  is only in sources.md, so `model_name` is uncertain with reason
  `document covers several models; target variant is not stated in the document`.
