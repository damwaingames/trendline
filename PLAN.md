# Plan: trendline

Temporary. The last step deletes this file. It will be public, so it holds no real health figures.

## Goal

A terminal app that turns raw weigh-ins and daily food totals into a trend weight, a TDEE and weekly calorie and macro targets, for anyone who sets up their own profile. It's built for people the standard formulas get wrong, so it works from their own data and assumes nothing from sex or gender. Food is still logged in an app such as MacroFactor. Only the day's totals come here.

## Decided

**Stack and data**
- Python 3.15 or newer, Textual for the app, Typer for the commands, installed with `uv` or `pipx`. Bare `trendline` opens the app.
- Slow modules, such as openpyxl, Textual and the model, are imported with `lazy`, so simple commands start quickly.
- One SQLite file per person in their user data folder, outside the repo. No accounts or cloud.
- Store raw entries, plus the calories given for each week and what they were worked out from, because the weekly cap needs last week's, home compares the two, and neither can be recalculated after a setting changes. Calculate trend, TDEE and targets when asked.
- Public repo, AGPL-3.0, made-up sample data only.

**Profile (all editable)**
- Age, height, units for weight and for measurements separately.
- For the starting TDEE guess only: activity, and a choice of formula: higher, midway or lower (Mifflin-St Jeor with +5, -78 or -161). Setup says it only matters for the first few weeks. Never ask for sex or gender.
- Phase: cutting, maintenance or bulking. Rate in % of body weight a week. Calorie floor.
- Goal: weight, BMI, body fat %, or a mix: a BMI milestone, then a body fat finish shown as a weight range.
- A body fat goal becomes a weight range using lean mass from a DEXA or an entered estimate, and an assumed share of loss that is lean (15-25%).

**Logging**
- Everything can be logged in the app. The CLI is a shortcut.
- Daily dialog: weight with its date (today), food and fibre with their own date (yesterday), any field blank. Measurements dialog: 13 fields and a date. "Save and next" moves on a day. Picking a date with data loads it for editing, and asks first if that would replace what's been typed. A reading from another scale has its own field with that scale's name.
- `log weight 90.1 30%`: today, body fat optional.
- `log food 2400 180p 70f 250c 35fi`: yesterday, macros and fibre in any order, all optional.
- `log all 90.1 30% 2400 180p 70f 250c`: weight and body fat today, food yesterday. The first plain number is weight, the second calories. The rest go in any order.
- `log dexa 31.5%` and `log estimate 28-32%`: today, saved apart from the scale's reading.
- `log remove 2026-01-31`: lists what's logged on that date and asks which one to remove.
- `log measurements`: prompts for each. `trend`: trend weight and TDEE with its range. `targets`: works out the week, or with `--from` the week from a past date. `breaks`: add, list or remove a break. `days`: name day types, set their weekdays, or change one date. `scales rename`: change a scale's name, on its past readings too.
- `log` commands take `--date` and ask before replacing an entry. For `log all` it is the morning's date, and food goes on the day before.
- Keep calories as entered, even when the macros don't add up to them.

**Body fat**
- MacroFactor exports don't say where a reading came from, so importing asks for the source, by date range.
- Each reading records its source (DEXA, by eye, or which scale and mode) and can be a range. Never trend across sources.
- Scale body fat never feeds trend or TDEE. It feeds fat-free mass, and so macros, body fat goals and the body fat widget, only when there's no DEXA or estimate. Then it's the average of the current scale's readings over the 7 days up to the date being worked out. A setting, on by default, turns that off.
- The scale report compares only with a DEXA or an estimate, never with the scale itself.
- The scale report's main question is whether the scale moves when it should. It compares how far the scale has moved with how far the app's own estimate has, and says so in one sentence. It says that the estimate assumes how much of the loss is lean, and marks DEXA readings as the strongest check.
- After resetting a scale, the user gives it a new name in settings. The report starts a new section and keeps the old one to compare. Renaming a scale, with R on Body or `scales rename`, is different: it changes the name on all that scale's readings, and in settings if it's the current one. It refuses a name another scale has, ignoring capitals, because that would mix their readings.

**TDEE**
- Worked out from intake and weight only, with a range. No manual override.
- Method: a Kalman filter over three values: true weight, temporary water, and TDEE. Daily: weight += (intake - TDEE) / 7700; water fades by a factor; TDEE drifts slowly. A weigh-in measures weight + water + noise.
- The trend weight is the model's weight plus its water, with the water smoothed by an exponential average (0.25 for each new day). Without the water, the trend sat above the weigh-ins through a long loss that was faster than the model expected, because the lasting gap went into water. It's the trend everywhere one is shown or used.
- Settings: water fade 0.93 a day and spread 1.0 kg, weigh-in noise 0.5 kg, TDEE drift 15 kcal a day, starting uncertainty 500 kcal. Drift stays at 15 because, with less, the range misses the truth for made-up people whose TDEE changes.
- A missed food day counts as the recent average, with less certainty. With no food logged in the last four weeks, weight says nothing about TDEE.
- New users start from a standard formula, labelled as a guess. Their data takes over.
- Other apps' trend and TDEE are for comparison only, never inputs. MacroFactor's trend can include the goal rate, and it revises past values.

**Targets**
- Calculated weekly on request: calories = TDEE adjusted for phase and rate, never below the floor. If the floor wins, say what rate it allows.
- When cutting, if the last 4 weeks' loss is already at least 90% of the target rate, don't set calories below what was actually averaged over those weeks, and say why. The TDEE estimate can lag, and recent results are better evidence. The 90% stops small wobbles from flipping the calories. This beats the weekly cap, and the floor beats both.
- If that loss is over 120% of the target rate, raise calories to what should give the target rate: the calories averaged, plus the extra loss at 7,700 kcal per kg. A raise goes at most 150 kcal above the last target for each full week since it (at least one), like the weekly cap, or 150 above the calories averaged if that target wasn't for cutting or there isn't one. It never gives less than the other rules would. Home and `targets` say why, and `targets --from` does the same.
- Changes capped at 150 kcal a week, except when a break starts or ends, or the phase changes. Within seven days the week's target stays, unless the rate, phase, calorie floor, day types or breaks change, which replaces it. If the phase changed or a break started or ended, that starts a new week. The cap applies to the daily average.
- Days can differ. The user names day types (such as boxing, lifting, running, rest), gives each one extra calories or none, and sets which weekdays they fall on. A week's plan can be changed without changing the usual pattern.
- Extra calories go to carbs. Protein and the fat floor stay the same. Other days drop so the weekly total still matches the target rate.
- The calorie floor applies to every day. If the extras would push other days below it, the weekly total rises, and the app shows the slower rate that gives.
- Protein and fat are per kg of current estimated fat-free mass (FFM), and carbs get what's left.
- Current FFM: start from the latest DEXA or entered estimate, then take off the assumed lean share of the weight lost since. It's a range, so use the middle and show which reading it came from. With no DEXA or estimate, use the scale's 7-day average if the setting allows it. For a saved week, that's the 7 days up to when its targets were given, so macros don't move with the scale midweek. If there were no readings by then, it's the 7 days up to today. With neither, use goal weight. Say which was used.
- Protein is a single value or a range the user picks, such as 1.8 or 1.4-2.0. The default is 1.8. With a range, carbs are a range too: more protein means fewer carbs.
- The fat floor is the user's to set, with a default of 0.6. The usual advice is partly about the body making its own sex hormones, so it can be lower for someone whose hormones come from medication. The setting's help text says this. The app never asks why, and never overrides the choice.
- Maintenance breaks: two weeks at estimated TDEE, on dates the user picks, suggested from week 12 and pushed at week 16. Editable. Past breaks can be entered too, so the count starts from the last real one.

**Measurements**
- BMI, waist-to-hip and waist-to-height always. UK dress and bra sizes optional. Dress size compares chest (not underbust), waist and hip with the size table and takes the largest.

**App screens**
- A bar along the top shows five screens, switched with the number keys: 1 Home, 2 Charts, 3 Body, 4 Plan, 5 Log. Letters do things, and Escape goes back to home. Logging a day and settings work from every screen. Keyboard first, with the mouse working too, and everything usable at 80x24.
- Home is mostly for a weekly check-in. Daily logging is more often done from the command line. No streaks, nagging or red for going over.

**Home**
- The weekly report stays on the left: calories and macros with the change from last week and why, the calories for each kind of day when days differ, actual and target rate, weeks since the last break and the next one planned, and days missing in the last week. The actual rate comes from the trend over the last 4 weeks, or since the first weigh-in if that's shorter.
- Widgets are on the right and scroll. The first one is large. The rest are small, three across at 80x24.
- Default widgets, in order: weight, TDEE, calories, protein, fat, carbs, fibre. Body fat and each measurement can be turned on. E lists every stat to tick with Space and move with U and D, saved with the profile. At least one stays on.
- Opening the app never changes targets. When a new week is due, home shows old and new, and A accepts. Changing the rate, phase, calorie floor, day types or breaks midweek offers updated targets the same way, and so does a planned break starting or ending. New weigh-ins and food alone don't.
- The `targets` command follows the same rule. Midweek it shows the saved targets unchanged. When a new week is due, or one of those changes happens, it works out new ones and saves them without asking.
- `targets --from` works out the week starting on a past date as if it had been run then: weigh-ins up to that date, food up to the day before, body fat readings up to that date, and any break that was on. Settings are the current ones. It needs food on each of the 28 days before, and a weigh-in on that date or the day before. If not, it lists what's missing and saves nothing. The weekly cap compares with the saved week before it.
- If that week overlaps saved ones, it shows old and new and asks first. A week that started earlier keeps its days up to the new one, and any that start during the new one are replaced. The next week is due seven days after the date.
- Food is bars from zero, with gaps for missed days. Each day is marked with the target it had at the time. Past macro targets aren't saved, so they're recalculated from that week's calories and the body fat readings there were by the end of it. The mark is an orange line in front of the bars, and a bar over its target shows above it. On home, targets at least 5% apart are drawn at least half a row apart, so different day types don't look the same. The closest ones share a line only if there aren't enough rows. Fibre has an optional target, blank by default. Past days are marked with the current one.
- Weight, TDEE, body fat and measurements are lines. They don't start at zero, but always cover at least 2 kg, 300 kcal, 4 points or 4 cm. On weight, the trend is the line and scale readings are dots.
- W switches daily widgets between 7, 14 and 28 days, starting at 7 each time the app opens. When there are more days than columns, each bar is the average of two or more days. Past 14 days, the first and last dates replace the letters. Food ends yesterday, because today's isn't logged until tomorrow. Measurements show the last 7 values.
- The body fat widget shows the app's own estimate with its range, and says what it came from. Each day uses the latest DEXA or estimate there was by then, so it starts at the first one. With none at all, each day is the scale's average over the 7 days up to it, if the setting allows it. One graph never mixes the two.
- Arrow keys or the mouse move between widgets. Enter opens that stat's chart.
- With little data the layout stays the same, and each widget says what it needs. If a setting is missing, the report names it and opens settings. While TDEE is mostly a guess, its widget says so.

Rough layout at 80x24, with made-up numbers. Each small widget has a graph like the ones shown:

```
 1 Home  2 Charts  3 Body  4 Plan  5 Log               Sat 19 Dec · last 7 days
                          ┏━ Weight ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━ 82.1 kg ┓
 THIS WEEK                ┃ trend, -0.35 in 7 days                             ┃
 2150 → 2090 kcal a day   ┃    •                                               ┃
 TDEE estimate fell by 60 ┃    ⢀⣀⣀⣀⣀⣀⣀⣀⣀⣀⣀⣀⣀⡀•                     •           ┃
 a to accept              ┃           •     ⠈⠉⠉⠉⠉⠉⠉⠉⠉⠉⠉⠉⠉⠉⠉⠉⠑⠒⠒⠒⠒⠒⠒⠒⠒⠒⠒⠒⠒⠒•    ┃
                          ┃                                 •                  ┃
 Protein  110 g           ┃    S      M      T      W       T      F      S    ┃
 Fat      45 g or more    ┗━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┛
 Carbs    311 g           ┌─ TDEE ─── 2540 ┐┌─ Calories 2165 ┐┌─ Protein ─ 108 ┐
                          │ 2410 to 2670   ││ target 2150    ││ target 110     │
 RATE                     │                ││ ▁▁▁▁▁▁▁▁▁▁▁▁▁  ││ ▁▁▁▁▁▁▁▁▁▁▂▁▁  │
 Losing 0.42% a week      │  ⠒⠒⠒⠒⠒⠒⠒⠤⠤⠤⠤⠤⠄ ││ █ █ ▇   █ █ █  ││ █ ▆ █   ▇ █ ▆  │
 Target 0.5%              │                ││ █ █ █   █ █ █  ││ █ █ █   █ █ █  │
                          │ S M T W T F S  ││ S S M T W T F  ││ S S M T W T F  │
 BREAK                    └────────────────┘└────────────────┘└────────────────┘
 9 weeks since the last   ┌─ Fat ──── 61 g ┐┌─ Carbs ─ 294 g ┐┌─ Fibre ── 27 g ┐
 Next 4 to 17 Jan         │                ││                ││                │
```

**Other screens**
- Charts: one large chart at a time. Left and right change the stat. W switches between 1, 3 and 6 months, 1 year and everything, starting at 3 months. Breaks are shaded, and TDEE shows its range as a band. Food charts are home's bars, drawn larger: up from zero, with the orange target line in front on days that had a target, and nothing marked on days without one. A line of text gives the average over and under, and how many days of each. When there are more days than columns, each bar is an average of several, and the chart says how many. The top row stays free of bars, so a break always shows.
- Body: a table of measurements, ratios and BMI with the latest value and the change since the last and the first. When cutting, a fall is green and a rise is red. When bulking it's the other way round. In maintenance, breaks included, or with no phase set, changes have no colour. A change that rounds to zero is a plain 0. Enter opens a row's chart. BMI uses the trend weight. A ratio or a size needs its measurements from the same date, and a row says what it needs if there are none. BMI and the ratios can be home widgets too. Z turns dress and bra sizes on or off, and they have no chart. A bra band is the underbust to the nearest 2 inches, with a cup for each inch the chest is over it. The scale report goes below, and Tab moves to it. It compares the first and last week of each scale's readings with the estimate on the same dates, worked out from the latest DEXA or estimate, backwards too. Each scale has a small table with Start, Now and Change for the scale and the estimate, where Change matches the rounded figures beside it. One sentence then says that they moved in opposite directions (by at least 0.5 points each), or that the scale barely moved while the estimate did, moved less, moved about as much, or moved more. Under 0.5 points apart counts as about as much, and so does neither moving by 0.5. That sentence adds how many points higher or lower the scale reads now. With under two weeks of readings, it says it's too soon to compare. Numbers only, with no healthy ranges or labels.
- Plan: this week's days, the usual week with its day types, and breaks, newest first. Tab moves between them, Enter edits, N adds, and D removes after asking. Enter on a day in this week changes only that date, and the first choice puts it back to usual. The days start from when the week's targets were given, with the calories that were accepted. If changes since mean home has new targets, the top bar says so. A weekday given to one type leaves its old one. A day type's name can't be changed, and a new one can't take a name that's in use. A new break can't overlap another, and is two weeks long if its last day is left blank. P works out the week from a past date, with the same rules and numbers as `targets --from`. It shows the targets, and any saved weeks they would replace or cut short, before asking whether to save them.
- Log: one row per day, newest first, with empty rows for missed days, except in gaps of over a year. A tick under M means that day has measurements. Enter opens that date's weight and food together. "Log a day" still pairs today's weight with yesterday's food. M opens that date's measurements. D lists the day's entries. Picking one asks before removing it, with its details. Only Y or the Yes button removes it, No is selected to start with, and N or Escape goes back to the list. G goes to a date, adding rows if it's before the first entry. `[` goes back a month and `]` goes forward, stopping at each end.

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
- [x] **6a. Screen bar.** Five screens and the keys to switch between them. The current list of entries moves to Log as it is. The others are empty for now.
  Check: with the test pilot, reach every screen by number key and mouse, go back with Escape, and log a day from each one. Typing digits in a dialog doesn't switch screens.
- [x] **6b. Home widgets.** The default widgets with their graphs, moving between them, and what each shows with little data. Enter opens an empty chart screen for now.
  Check: tests for the minimum ranges, gaps on missed days, bars starting at zero, a bar over its target, and a target that changed partway through the 7 days. Screenshots at 80x24 and 120x36, with full history and with none.
- [x] **6c. The weekly report.** The left side of home, accepting targets, and `targets` no longer changing them midweek.
  Check: opening home when a week is due saves nothing until A is pressed. Logging a weigh-in midweek offers nothing. Changing the rate, phase, a day type or a break does, and so does a planned break starting or ending midweek. Running `targets` twice in a week with a new weigh-in between gives the same numbers. With higher days set, the report shows both amounts. Each reason for a change is shown, and a missing setting is named.
- [x] **6d. Choosing widgets.** The list to tick and reorder, 7, 14 and 28 days, and the optional fibre target.
  Check: turn on body fat and a measurement, move one to the top, restart, and they stay. Every widget can be reached by scrolling at 80x24. Body fat ignores scale readings once there's a DEXA or estimate, and fibre has no mark until a target is set.
- [x] **6e. The log.** One row per day, opening a day, removing from it, and jumping around.
  Check: a day with weight, food, two body fat readings and measurements is one row, and D removes only the one picked. Enter opens both dates on the row's date. Go to a missed day, fill it in, and move back a month.
- [x] **6f. Two fixes in the dialogs.** If the new date already has entries, ask before they replace what's been typed. No puts the old date back and keeps the typing. If it has none, the typing moves along without asking, as now. Also, a reading from another scale shows in its own field with that scale's name, next to the current scale's, and editing it keeps its scale.
  Check: change the date after typing, answer both ways, and try an empty date. Nothing is asked when nothing was typed. Open a day with readings from two scales, change the old one, and the other stays the same.
- [x] **6g. Charts.** The full chart for every stat.
  Check: open a chart from a home widget, change the stat and the time range. Screenshots at both sizes with a break, a gap in the data, full history and none.
- [x] **6h. Body.** The measurements table, ratios, sizes and the scale report.
  Check: hand-worked examples for each ratio and for dress and bra sizes, including measurements between sizes and a missing one. In the scale report, try a scale that never moves, one that follows the estimate, one renamed after a reset, and no DEXA or estimate.
- [x] **6i. Plan.** This week's days, the usual week with its day types, and breaks.
  Check: change one date without changing the usual week, add and remove a day type, and add, edit and remove a break. An overlapping break is refused with the reason. `days list` and `breaks list` agree with the screen, and home offers updated targets.
- [x] **6j. Targets from a past date.** Working them out in the app, as `targets --from` does.
  Check: work out a past week and get the same numbers as `targets --from`. A missing food day is named and nothing is saved. A week that overlaps saved ones shows old and new, and saying no changes nothing.
- [x] **7. Ready for other people.** README with install, setup and the CSV template.
  Check: install from a clean clone with `uv tool install` and follow the README using made-up data. Search the tracked files and git history for real figures before the repo goes public.
- [ ] **8. Delete this file.**
