# Plan: trendline

Temporary. The last step deletes this file. It will be public, so it holds no real health figures.

## Goal

A terminal app that turns raw weigh-ins and daily food totals into a trend weight, a TDEE and weekly calorie and macro targets, for anyone who sets up their own profile. It's built for people the standard formulas get wrong, so it works from their own data and assumes nothing from sex or gender. Food is still logged in an app such as MacroFactor. Only the day's totals come here.

## Decided

**Stack and data**
- Python 3.15 or newer, Textual for the app, Typer for the commands, installed with `uv` or `pipx`. Bare `trendline` opens the app.
- Slow modules, such as openpyxl, Textual and the model, are imported with `lazy`, so simple commands start quickly.
- One SQLite file per person in their user data folder, outside the repo. No accounts or cloud.
- Store raw entries, plus the calories given for each week, because the weekly cap needs last week's and it can't be recalculated after a setting changes. Calculate trend, TDEE and targets when asked.
- Public repo, AGPL-3.0, made-up sample data only.

**Profile (all editable)**
- Age, height, units for weight and for measurements separately.
- For the starting TDEE guess only: activity, and a choice of formula: higher, midway or lower (Mifflin-St Jeor with +5, -78 or -161). Setup says it only matters for the first few weeks. Never ask for sex or gender.
- Phase: cutting, maintenance or bulking. Rate in % of body weight a week. Calorie floor.
- Goal: weight, BMI, body fat %, or a mix: a BMI milestone, then a body fat finish shown as a weight range.
- A body fat goal becomes a weight range using lean mass from a DEXA or an entered estimate, and an assumed share of loss that is lean (15-25%).

**Logging**
- Everything can be logged in the app. The CLI is a shortcut.
- Daily dialog: weight with its date (today), food and fibre with their own date (yesterday), any field blank. Measurements dialog: 13 fields and a date. "Save and next" moves on a day. Picking a date with data loads it for editing.
- `log weight 90.1 30%`: today, body fat optional.
- `log food 2400 180p 70f 250c 35fi`: yesterday, macros and fibre in any order, all optional.
- `log all 90.1 30% 2400 180p 70f 250c`: weight and body fat today, food yesterday. The first plain number is weight, the second calories. The rest go in any order.
- `log dexa 31.5%` and `log estimate 28-32%`: today, saved apart from the scale's reading.
- `log remove 2026-01-31`: lists what's logged on that date and asks which one to remove.
- `log measurements`: prompts for each. `trend`: trend weight and TDEE with its range. `targets`: works out the week. `breaks`: add, list or remove a break. `days`: name day types, set their weekdays, or change one date.
- `log` commands take `--date` and ask before replacing an entry. For `log all` it is the morning's date, and food goes on the day before.
- Keep calories as entered, even when the macros don't add up to them.

**Body fat**
- MacroFactor exports don't say where a reading came from, so importing asks for the source, by date range.
- Each reading records its source (DEXA, by eye, or which scale and mode) and can be a range. Never trend across sources.
- Scale body fat is only used to report how wrong the scale looks. It never feeds trend, TDEE, goals or targets.

**TDEE**
- Worked out from intake and weight only, with a range. No manual override.
- Method: a Kalman filter over three values: true weight, temporary water, and TDEE. Daily: weight += (intake - TDEE) / 7700; water fades by a factor; TDEE drifts slowly. A weigh-in measures weight + water + noise.
- Settings: water fade 0.93 a day and spread 1.0 kg, weigh-in noise 0.5 kg, TDEE drift 15 kcal a day, starting uncertainty 500 kcal. Drift stays at 15 because, with less, the range misses the truth for made-up people whose TDEE changes.
- A missed food day counts as the recent average, with less certainty. With no food logged in the last four weeks, weight says nothing about TDEE.
- New users start from a standard formula, labelled as a guess. Their data takes over.
- Other apps' trend and TDEE are for comparison only, never inputs. MacroFactor's trend can include the goal rate, and it revises past values.

**Targets**
- Calculated weekly on request: calories = TDEE adjusted for phase and rate, never below the floor. If the floor wins, say what rate it allows.
- When cutting, if the last 4 weeks' loss is already at or above the target rate, don't set calories below what was actually averaged over those weeks, and say why. The TDEE estimate can lag, and recent results are better evidence. This beats the weekly cap, and the floor beats both.
- Changes capped at 150 kcal a week, except when a break starts or ends, or the phase changes. Asking again within seven days replaces that week's target, unless the phase changed or a break started or ended, which starts a new week. The cap applies to the daily average.
- Days can differ. The user names day types (such as boxing, lifting, running, rest), gives each one extra calories or none, and sets which weekdays they fall on. A week's plan can be changed without changing the usual pattern.
- Extra calories go to carbs. Protein and the fat floor stay the same. Other days drop so the weekly total still matches the target rate.
- The calorie floor applies to every day. If the extras would push other days below it, the weekly total rises, and the app shows the slower rate that gives.
- Protein and fat are per kg of current estimated fat-free mass (FFM), and carbs get what's left.
- Current FFM: start from the latest DEXA or entered estimate, then take off the assumed lean share of the weight lost since. It's a range, so use the middle and show which reading it came from. Scale body fat never feeds it. With no DEXA or estimate, use goal weight instead and say so.
- Protein is a single value or a range the user picks, such as 1.8 or 1.4-2.0. The default is 1.8. With a range, carbs are a range too: more protein means fewer carbs.
- The fat floor is the user's to set, with a default of 0.6. The usual advice is partly about the body making its own sex hormones, so it can be lower for someone whose hormones come from medication. The setting's help text says this. The app never asks why, and never overrides the choice.
- Maintenance breaks: two weeks at estimated TDEE, on dates the user picks, suggested from week 12 and pushed at week 16. Editable. Past breaks can be entered too, so the count starts from the last real one.

**Measurements**
- BMI, waist-to-hip and waist-to-height always. UK dress and bra sizes optional. Dress size compares chest (not underbust), waist and hip with the size table and takes the largest.

## Steps

- [x] **1. Log from the command line.** Project setup, licence, checks, database, profile, and the `log` commands.
  Check: in an empty data folder, log each kind of entry and read it back on the right dates. A second entry for a date asks first.
- [x] **2. Import and export.** MacroFactor export, the CSV template, the existing tracker spreadsheet's measurements, and CSV export.
  Check: import made-up files in each format, including body fat from two sources split by date. Export, import into an empty database and get the same entries. Locally, import `data/` and compare row counts and the first and last rows.
- [x] **3. Trend and TDEE.** The model, the formula start, and a backtest script that compares it with an 84-day regression.
  Check: on made-up data with a known TDEE, the range contains it, including with missed days, a water swing and a two-week break. Changing scale body fat changes nothing. Run the backtest on `data/` locally, and report if the regression does better.
- [x] **4a. Goals, phases and weekly targets.** The `targets` command: goals, the three phases, current FFM, calories, macros, the calorie floor and the weekly cap. The same targets every day for now.
  Check: hand-worked examples for each phase, each goal type, a protein value and a protein range, a low fat floor, FFM from a DEXA, from an estimate and with neither, the calorie floor, the weekly cap, and a cut already at its target rate that keeps its calories, next to a slower one that doesn't.
- [x] **4b. Breaks and day types.** Planning breaks, entering past ones, and days with extra calories. Changing phase lifts the weekly cap, like a break starting or ending.
  Check: hand-worked examples for a week with higher days, one where the extras hit the floor, a break starting and ending, cutting to maintenance going straight to TDEE, and weeks 12 and 16 counted from a past break.
- [x] **5a. Removing entries, DEXA and estimates on the command line.** A `log remove` command, including one body fat reading when a date has several. Entering a DEXA or an estimate: for now `log` saves every body fat reading as a scale's. Values left out are still kept. Also two fixes. Another phase restarts the count of weeks cutting only if it lasted at least a week, or if no cutting target came before it. Day type names ignore capitals, so `Boxing` and `boxing` are the same.
  Check: remove one of two body fat readings on the same date, and the other stays. Enter a DEXA and an estimate, and see `targets` use them. Ask for targets on maintenance for one day in the middle of a cut, and the count carries on. Do it for a week, and the count restarts.
- [x] **5b. The app: setup and logging.** First-run setup, the daily and measurements dialogs, "Save and next". Removing entries, and entering a DEXA or an estimate, work here too. In the dialogs, clearing a field that had a value empties it.
  Check: drive it with Textual's test pilot: set up a new user, enter a week's backlog, then edit one day, clear one macro, and remove one of two body fat readings on the same date. Enter a DEXA and an estimate, and see `targets` use them.
- [ ] **6. The app: views.** Trend chart, TDEE with range, targets, phase and breaks, measurements and ratios, scale accuracy report.
  Check: screenshots using made-up data at a normal and a small terminal size, with full history and with none.
- [ ] **7. Ready for other people.** README with install, setup and the CSV template.
  Check: install from a clean clone with `uv tool install` and follow the README using made-up data. Search the tracked files and git history for real figures before the repo goes public.
- [ ] **8. Delete this file.**
