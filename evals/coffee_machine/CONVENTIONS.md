# Labelling conventions – coffee_machine

These rules define the ground truth for gold labels. They are fixed
before labelling starts and apply to every document in the gold set.
If a case is not covered, add a rule here first, then label.

## General
- One product per document. If a document covers several variants,
  the target variant is the one named in `sources.md`.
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
  weight.
- `manufacturer`: brand name as printed on the document (e.g.
  "Siemens", not the parent company "BSH").
- `model_name`: the model code exactly as printed, without the
  manufacturer name (e.g. "EP2230/10", "TP553G07", "X90"). Series
  or marketing names are not part of the gold value.
- `description`: generated text. Not scored against gold.

## Comparison rules for scoring
- Strings: compared after NFKC, whitespace collapse and casefold.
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
