# ADR 0005: Durations outside the Units row

- **Status:** Proposed, 2026-12-06. The maintainers' answers are in [Decision](#decision); they set *Accepted* after reading the record.
- **Issue:** [#348](https://github.com/LS-Instruments/op-mcp/issues/348)
- **Revisit:** 2027-07, with ADR 0002 ([#317](https://github.com/LS-Instruments/op-mcp/issues/317)). Revisit earlier if any of these happens:
  - an OpenProject release changes how it sends a duration field or a relation's lag;
  - OpenProject starts to schedule work packages in hours rather than in days;
  - another tool needs to publish a duration that isn't in hours;
  - agents misread these values, for example by reading a `duration` of "P3D" as 72 hours.
- **Scope:** two exceptions to the "Units" row of [ADR 0002](0002-output-contract.md), part 5: the duration fields of `get_work_package_allowed_values`, and a relation's lag. Everything else in ADR 0002 stands, and every other duration stays in hours.

## Context

### What ADR 0002 says

Line numbers are those of docs/adr/0002-output-contract.md at 88ac00c [V]:

- **Part 5, the conventions table** is "the schema review checklist; frozen with 2.0.0" (:209).
- **Row "Units"** (:217): "Dates are `date`. Timestamps are `datetime`, named `*_at`. Durations are hours (`float`, `*_hours`). Formattable text is its raw Markdown."
- **Row "Names"** (:213): "A field matching a tool parameter has its name."
- **D2** lists "changing a field's type, unit or meaning" as breaking (:259), and leaves changes of unit to review (:273).

docs/versioning.md says the same: from 2.0.0, changing a field's "type, unit or meaning" is breaking, so only in a major (docs/versioning.md:55-62). Changes of unit are judged in review, not by the schema-compatibility check (docs/versioning.md:108; CONTRIBUTING.md:175). Before 2.0.0 nothing is frozen, because nothing is released from `main` (docs/versioning.md:96-99).

The Units row fits most durations op-mcp publishes. A time entry's `hours` arrives as an ISO 8601 string such as "PT1H30M", and op-mcp already turns it into hours (utils/durations.py:16-37). Two values don't fit. While answering #277's design questions, the maintainers decided both (Q10 and Q24, below). An accepted record isn't rewritten (docs/adr/README.md; CONTRIBUTING.md, "Architecture decisions", step 5), so the exceptions need a record that amends ADR 0002, as [ADR 0003](0003-output-schema-corrections.md) and [ADR 0004](0004-render-only-hidden-fields.md) did.

### The two cases

**1. `get_work_package_allowed_values`** reports any form field the caller names, with its current value, its value after the proposed change, and the values it accepts (tools/work_packages.py:1421-1472) [V]. The `fields` parameter takes "API field names". For a plain field, today's text prints what OpenProject sent, as it sent it (`_link_value`, tools/work_packages.py:1364-1374) [V]. So a duration field prints as an ISO 8601 string, "PT2H" for example.

**2. A relation's lag.** The tools take a `lag` parameter, "Working days between the predecessor's finish and the successor's start" (tools/relations.py:148-155, :329-334) [V], and print it as "Lag: 2 days" (tools/relations.py:64-75).

### What OpenProject sends

From the source of the four supported versions, opf/openproject at tags v15.5.1, v16.6.10, v17.9.10 and v18.0.1 (the versions CI tests, .github/workflows/integration.yml:58-61), and for the lag also at v16.0.0 and v16.1.0, where its rules change. Line numbers are at v18.0.1 unless stated [V]:

- **Six fields have the type "Duration"** in the work package form schema: `estimatedTime`, `derivedEstimatedTime`, `remainingTime`, `derivedRemainingTime`, `duration` and `spentTime`. None of them has a list of allowed values. This holds in the recorded forms of all four majors (tests/contract/fixtures/{15,16,17,18}/work_package_form.json and work_package_form_status_based.json).
- **Five of them are hours.** Four are stored as hours, and `spentTime` is summed from the time entries (`spent_hours`, modules/costs/app/models/work_packages/spent_time.rb:49-62). All five are sent through `format_duration_from_hours` (lib/api/v3/work_packages/work_package_representer.rb:405-436; `spentTime` in modules/costs/lib/costs/engine.rb:291-296, and in the representer at :446 on 15, :449 on 16, :458 on 17).
- **`duration` is a count of days.** It is an integer column (db/migrate/tables/work_packages.rb:55). OpenProject sets it to the number of working days from start to finish, or of all days when `ignoreNonWorkingDays` is set (app/services/work_packages/set_attributes_service.rb:183-191; app/services/work_packages/shared/days.rb:36-38; app/services/work_packages/shared/working_days.rb:41-45). For a milestone, OpenProject sets `duration` to 1 (set_attributes_service.rb:186-188), but the API doesn't send the field (work_package_representer.rb:438-445, `if: ->(represented:, **) { !represented.milestone? }`), and the API description says "Not available for milestone type of work packages" (docs/api/apiv3/components/schemas/work_package_model.yml:89; :66 on 15).
- **But the API sends `duration` as hours too.** The getter is `format_duration_from_hours(represented.duration_in_hours)` (work_package_representer.rb:438-445), and `duration_in_hours` is `duration * 24` (app/models/work_package.rb:332-334). Writing it back divides by 24 (`parse_duration_to_days`, lib/api/v3/utilities/date_time_formatter.rb:112-116). The conversion is the same on all four tags. Only the rounding of seconds differs: `format_duration_from_hours` truncates them on 15 and 16 and rounds them on 17 and 18 (date_time_formatter.rb:88 at v15.5.1 and v16.6.10; :89-90 at v17.9.10 and v18.0.1). Whole hours and days come out the same.
- **So "D" means two things.** The ISO string comes from the ruby-duration gem, 3.2.3 on all four tags (Gemfile.lock). Its `iso8601` writes whole 24-hour days as "D" and never uses weeks (ruby-duration v3.2.3, lib/duration.rb:92-109). An `estimatedTime` of 30 hours is sent as "P1DT6H". A `duration` of 3 working days is sent as "P3D", which reads as 72 hours.
- **The API description is out of date.** docs/api/apiv3/components/schemas/work_package_model.yml calls `duration` "**(NOT IMPLEMENTED)** The amount of time in hours" (:82-89; :61-66 on 15). The code above is what runs.
- **A relation's lag is an integer number of working days.** OpenProject adds it with `WorkingDays#add_lag` on 15.x and 16.0.x (relation.rb:179, working_days.rb:54 at v15.5.1 and v16.0.0), and with `WorkingDays#with_lag` from 16.1.0 on. Both count only working days, whatever the work package's `ignoreNonWorkingDays` (app/models/relation.rb:178-183; working_days.rb:55-64, :114-121). The API sends it as an integer, and only for follows and precedes (lib/api/v3/relations/relation_representer.rb:63-71). It is 0 or more on 15.x and 16.0.x (relation.rb:128-132 at v15.5.1 and v16.0.0), and from −2000 to 2000 from 16.1.0 on (relation.rb:104-105, :131-134 at v16.1.0; :103-104, :130-134 at v18.0.1). The API description says "The lag in days between closing of `from` and start of `to`", minimum 0, on all four tags (docs/api/apiv3/components/schemas/relation_read_model.yml:50-55).
- **A working day has no length in hours for scheduling.** Whether a date is a working day depends on the weekdays and the non-working dates the admin sets (working_days.rb:100-102, :162-185). The code that schedules dates and lags doesn't read any hours-per-day setting.
- **The one hours-per-day figure is for display.** The setting `hours_per_day` (default 8) "will define what is considered a “day” when displaying duration in a more natural way" (config/constants/settings/definition.rb:688-693; :555-560 on 15). The API publishes it as `hoursPerDay` (lib/api/v3/configuration/configuration_representer.rb:86). Each instance can set it differently.

The responses recorded for #277 on all four majors (#360) agree [V]: `estimatedTime` and `remainingTime` arrive as "PT8H", "P1D", "P1DT8H" (32 hours) and "P3DT16H"; `duration` as "P1D" to "P21D"; `spentTime` as "PT0S", "PT2H" and "PT1H30M". A relation's `lag` arrives as an integer (2 when created with a lag, 0 after an update), and as null on a precedes relation created without one (tests/contract/fixtures/{15,16,17,18}/relation_created.json, relation_updated.json, relation_created_precedes.json).

From these [I]:
- **The field's API name says how to read the string.** The form schema types `duration` as "Duration", like the five hour fields. A conversion by schema type would turn 3 working days into 72 hours.
- **No conversion from working days to hours is right.** 24 hours a day is how the API encodes `duration`, not how long a working day is. `hoursPerDay` is a display setting, may differ between instances, and isn't used for scheduling.

### The maintainers' answers

On 2026-12-06 the maintainers answered #277's design questions ([#277 comment](https://github.com/LS-Instruments/op-mcp/issues/277#issuecomment-7455140848)) [V]. They accepted the recommendation of every question except Q11, including:

- **Q10 (a):** publish the duration fields of `get_work_package_allowed_values` as OpenProject sends them.
- **Q24 (a):** `lag: int | null`, with working days in the description.

The comment says that both depart from the Units row and are "recorded in a record amending ADR 0002 before the work-package writes and relations pull requests". This is that record.

## Options

No option adopts, replaces or drops a technology. All of them keep OpenProject's API as it is in 15–18, as described above. Under every option the schemas are frozen at 2.0.0, so moving from one option to another after that changes a field's type, unit or name: a major change. Adding a second field next to the first is minor under ADR 0002, D2 (a) [I].

### Q10. Duration fields in `get_work_package_allowed_values`

- **(a) Publish them as OpenProject sends them:** ISO 8601 strings. The field's API name, which the report publishes next to each value, says how to read the string.
  - The report stays field-agnostic. It needs no list of duration fields, and an OpenProject field added later is reported the same way [I].
  - The payload and the text show the same string.
  - Cost: an exception to the Units row. An agent has to parse ISO 8601, and has to know that "D" in `duration` is a working day. The field's description says so.
  - Semver: none before 2.0.0. Moving to hours later is major; adding an hours field next to the string is minor [I].
- **(b) Convert the known duration fields to hours** in the payload, as the Units row says.
  - Agents get numbers in one unit for the five hour fields.
  - The text keeps the ISO string through a hidden raw value (ADR 0004, D1 (c), kind 2), or switches to hours in a fix-first pull request.
  - `duration` doesn't fit: as hours it is 72 for 3 working days, which is wrong. Converted to days, one field mixes hours and days, depending on the field's name.
  - The report needs a list of the fields to convert. A field outside it still arrives as a string [I].
  - Semver: none before 2.0.0. The unit is then frozen.
- **(c) Type a fixed set of fields, and publish null plus a notice for the rest.**
  - Only the listed fields are published. Durations outside the set become null.
  - It drops facts the text shows, which ADR 0002, part 1 forbids ("The text never holds a fact the model lacks").
  - Semver: none before 2.0.0. Adding a field to the set later is minor.

### Q24. A relation's lag

- **(a) `lag: int | null`, with working days in the description.**
  - The name is the parameter's name (row "Names"), so an agent passes the value back to `lag` unchanged.
  - The value is OpenProject's, an integer.
  - Cost: an exception to the Units row, and the unit is only in the description, unlike `*_hours`.
  - Semver: none before 2.0.0. A rename or a change of unit later is major.
- **(b) `lag_days: int | null`.**
  - The unit is in the name, as with `*_hours`.
  - The name differs from the parameter, against row "Names". "days" may still be read as calendar days unless the description says working days [I].
  - Semver: as (a).
- **(c) Hours, as the Units row says** (`lag_hours: float`).
  - Wrong: a working day has no length in hours for scheduling (Context). Through `hoursPerDay`, the value would change when an admin changes a display setting [I].
  - An agent has to convert back to working days for the `lag` parameter.
  - Semver: as (a).

## Recommendation

- **Q10 (a).** The report is field-agnostic, and a field that mixed hours and days would mislead more than OpenProject's own format. The field's API name tells the format.
- **Q24 (a).** It matches the `lag` parameter an agent passes back. A lag is OpenProject's integer count of working days, and no value in hours is right for it (Context), so this record makes it an explicit exception to the Units row.

## Decision

Taken by the maintainers on 2026-12-06 ([#277 comment](https://github.com/LS-Instruments/op-mcp/issues/277#issuecomment-7455140848)): **Q10 (a) and Q24 (a), as recommended.**

- **Q10 (a):** `get_work_package_allowed_values` publishes the duration fields (`estimatedTime`, `remainingTime`, `duration`, `spentTime` and the `derived…` ones) as OpenProject sends them: ISO 8601 strings, with the format given by the field's API name.
- **Q24 (a):** a relation's lag is `lag: int | null`, in working days, which its description says.

This amends ADR 0002, part 5, row "Units", for these two cases only. ADR 0002 otherwise stands, and is not rewritten (docs/adr/README.md).

## Consequences

- **What is amended:** ADR 0002's Units row reads, in effect: "Durations are hours (`float`, `*_hours`), except as ADR 0005 allows." Every other duration op-mcp publishes stays in hours.
- **Work:**
  - The work-package writes and reports pull request (#277) publishes the duration fields of `AllowedField`'s current and proposed values as strings. Their description says:
    - for `estimatedTime`, `remainingTime`, `spentTime` and the `derived…` ones, the string is hours, with a day of 24 hours ("P1DT6H" is 30 hours);
    - for `duration`, each "D" is one working day, or one day when `ignoreNonWorkingDays` is set, and the value is null for a milestone, for which OpenProject doesn't send `duration`.
  - The relations pull request (#277) publishes `lag: int | null`, described as working days between the predecessor's finish and the successor's start, for follows and precedes only, null when the relation has none, and negative from OpenProject 16.1 on.
  - Done when this record is accepted, in #348:
    - ADR 0002's Status line becomes "Amended by ADR 0003 (D2), ADR 0004 (parts 1, 2 and 5) and ADR 0005 (part 5, Units)", and the note under the index in docs/adr/README.md names ADR 0005.
    - `/add-tool` step 5 (.claude/commands/add-tool.md:78-79) and the `mcp-reviewer` checklist (.claude/agents/mcp-reviewer.md:173-174) add "except as ADR 0005 allows" to the hours rule.
  - Both pull requests merge only after this record is accepted.
- **Rules out:**
  - converting `duration` or a lag to hours;
  - another duration outside hours without a new record.
- **Semver:** none before 2.0.0. From 2.0.0 both are frozen. Moving either to hours, or renaming `lag`, is major. Adding an hours field next to them is minor. The schema-compatibility check can't see a unit change, so review must (docs/versioning.md:108).
- **Version caps:** none set or changed.
- **Signals that this is wrong before the revisit:**
  - an agent reads a `duration` string as hours, or a lag as calendar days or hours;
  - agents ask for hours that the ISO strings make hard to get.

## Still unverified

- **No recorded lag is negative.** Negative lags (16.1 on) rest on the source alone.
- **`hoursPerDay` is used for display only:** this rests on its description and on the scheduling code read above (working_days.rb, relation.rb, set_attributes_service.rb, date_time_formatter.rb), not on every use in OpenProject.
- **Custom fields** were not checked for a duration format.
