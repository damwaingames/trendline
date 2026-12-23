# trendline

A terminal app that turns your weigh-ins and daily food totals into a trend weight, a TDEE (the calories you burn in a day) and weekly calorie and macro targets.

Standard formulas guess your TDEE from averages, and for some people the guess is a long way out. trendline uses one only as a starting point. Once you have logged weight and food for a few weeks, your own data decides. It never asks for your sex or gender.

You still log meals in another app, such as MacroFactor. trendline only needs each day's totals. Everything stays in one file on your computer, with no account.

## Install

trendline needs Python 3.15. [uv](https://docs.astral.sh/uv/getting-started/installation/) is the easiest way to install it, because it downloads the right Python if you don't have it:

```sh
uv tool install git+https://github.com/damwaingames/trendline-tui
```

Before you update, [make a copy of your data](#your-data). Once a new version has opened it, you may not be able to go back to the old one. Then run:

```sh
uv tool upgrade trendline
```

## Set up

Run `trendline` to open the app. The first time, it asks for your settings. You can change them at any time with S.

- Height, age, activity and formula are only for the first TDEE guess. If you can't tell which formula to pick, `midway` is between the other two.
- Phase is cutting, maintenance or bulking.
- Rate is how much to lose or gain each week, as a % of your weight.
- Calorie floor is the lowest daily target you want. Targets never go below it.

You can do the same from the command line:

```sh
trendline profile --height 168cm --age 35 --activity 1.4 --formula midway
trendline profile --phase cutting --rate 0.5 --calorie-floor 1500
```

### Body fat

Protein, fat and carb targets depend on how much of you isn't fat. trendline works that out from the first of these you have:

1. The latest DEXA scan or your own estimate.
2. The average of your scale's body fat readings over the last 7 days.
3. Your goal weight.

Home scales vary a lot, and can be a long way out. A DEXA or an estimate takes over from the scale as soon as you log one. To stop using the scale, turn off "Use its body fat" in settings, or run:

```sh
trendline profile --no-scale-body-fat
```

Your trend weight and TDEE never use body fat.

## Log each day

In the app, press L. It asks for today's weight and yesterday's food. Every screen lists its keys along the bottom.

There are commands for it too:

```sh
trendline log weight 74.2
trendline log food 2150 120p 65f 240c 28fi
trendline log estimate 28-32%
trendline trend
trendline targets
```

`log food` takes calories first, then any of protein, fat, carbs and fibre in any order. It saves to yesterday unless you add `--date 2026-01-31`. `trendline --help` lists the other commands.

When you start eating less, you lose some water in the first week or two, and it comes back when you eat more again. trendline expects this, and learns how much it is for you, so it isn't mistaken for a change in your TDEE. If you're new, it assumes you were at maintenance before you started logging. If you were already eating less, your TDEE can read about 100 kcal too low for the first month, unless you also log the food you ate before your first weigh-in.

For the most accurate TDEE, log your food every day. If you miss a day, trendline fills it in with your recent average, and works out whether you tend to eat more or less than that on days you don't log. That's a guess, but it means a few big days you didn't log are less likely to be mistaken for a lower TDEE. If you log most days, your targets come down less to make up for those days, so you may lose more slowly than your rate. If you log three days a week or fewer, there's too little to go on, and your TDEE can still read too low. After a week with nothing logged, it stops guessing until you log again.

If it looks like you eat a lot more, or move less, on days you don't log, trendline mentions it with that week's targets, once you've accepted them. Rough figures for those days would make your TDEE more accurate, as long as they aren't usually too low. It has to look that way in each of the last four weeks, so not logging for a week or two because you're ill or away shouldn't bring it up if you usually log every day. Once it has, it won't again for at least four weeks.

If a weigh-in is far from your trend, trendline asks before it saves it, in case it's a typo. It also asks before it saves more than 10,000 kcal for one day, and won't save more than 1,000,000. If an older version saved a day over that, it stays in your log, marked with ×, but isn't counted. If you save a weigh-in that's very far out, it's set aside: your trend and TDEE don't use it. The Log screen marks it with ×, and the weight graph with ×, or ↑ or ↓ if it's off the top or bottom. If your next weigh-in agrees with it, trendline accepts the new weight and your trend moves to it.

## Each week

Your targets last a week. When it's time for new ones, they appear on the Home screen, and you press A to accept them. You also get new ones if you change your phase, rate, calorie floor or day types. On the command line, `trendline targets` shows this week's targets and saves new ones when they're due.

If you eat more on some days, such as when you train, add a day type with the extra calories. Your other days go down a little to make up for it, so your average for the week stays the same.

If you want some time off from cutting, plan a break. Your targets go up to your TDEE until it ends, which is after two weeks unless you choose another date.

Add day types and breaks on the Plan screen, or with commands:

```sh
trendline days set boxing 300 mon wed
trendline breaks add 2026-02-01
```

## The five screens

Press 1 to 5 to switch screens, or click their names at the top.

1. Home shows this week's targets and how you're doing. Press E to choose which widgets it shows.
2. Charts shows how your weight, TDEE, food and measurements change over time. The left and right arrow keys move between charts.
3. Body shows your measurements, and how your scale's body fat readings compare with your latest DEXA or estimate. It can also show clothing sizes.
4. Plan has your day types and breaks, and your calories for each day this week.
5. Log has everything you've entered. Pick a day and press Enter to change it.

### Clothing sizes

Body can show a size for each garment, worked out from your measurements. Each one is off until you choose a size system for it in settings, or on the command line, such as `trendline profile --trouser-size in`.

- Dresses, from chest, waist and hip: UK, US or DE/NL.
- Bras, from underbust and chest: UK, EU, US or AU/NZ.
- Trousers, from waist: in or EU.
- Shirts, from neck: in or cm.
- Jackets, from chest: UK/US or EU.

Each system comes from a published size chart. A measurement past either end of its chart shows "no size". Sizes are only a guide, because brands cut differently.

## Import your history

```sh
trendline import history.xlsx
```

This reads a MacroFactor export (`.xlsx`) or a CSV file. Exports don't say where body fat readings came from, so it asks. It also asks before it replaces anything you've already logged.

In MacroFactor's Body Metrics sheet, Bust becomes trendline's chest and Chest becomes underbust. If you never filled in Bust, Chest stays as chest. The sheet's visual body fat readings are saved as your own estimates. They can change your targets, so trendline asks before it adds them.

### CSV template

Save this as `history.csv` and replace the numbers with your own:

```csv
date,weight_kg,kcal,protein_g,fat_g,carbs_g,fibre_g,body_fat,body_fat_method,body_fat_device,waist_cm,hip_cm
2026-01-05,74.6,2210,118,71,251,26,31.4,scale,Bathroom,84,102
2026-01-06,74.3,2080,124,62,236,,,,,,
2026-01-07,,2340,109,83,262,31,28-32,eye,,,
```

Only `date` is required, written as `2026-01-31`. Leave out any column you don't need, and leave a cell blank if you have nothing for that day.

- Weight can be `weight_lb` instead, and measurements can end in `_in` instead of `_cm`.
- `body_fat` is a percentage or a range. `body_fat_method` is `scale`, `dexa` or `eye`, and `body_fat_device` is the name of the scale.
- The other measurements are `abdomen`, `neck`, `shoulders`, `chest`, `underbust`, and `left_` and `right_` for `upper_arm`, `forearm`, `wrist`, `thigh`, `calf` and `ankle`.

A day can have more than one body fat reading. Give each extra one its own row with the same date.

## Your data

Your entries and settings are in `trendline.db`, in your user data folder:

| System | Folder |
| --- | --- |
| Linux | `~/.local/share/trendline` |
| macOS | `~/Library/Application Support/trendline` |
| Windows | `%LOCALAPPDATA%\trendline` |

To keep it somewhere else, set `TRENDLINE_DATA_DIR` to another folder. To back everything up, copy `trendline.db`. `trendline export backup.csv` writes every entry to a CSV file that `import` can read, but leaves out settings, day types, targets and breaks.

## How well it predicts your weight

```sh
trendline feedback feedback.toml
```

This writes a short text file with scores for how well trendline predicted your next weigh-in, and your weight 4 weeks ahead. It has them for the settings the model uses now, and with some of them a bit lower or higher. Scores from many people, compared in groups with similar results, could show which settings to change.

You need about four months of weighing in at least twice a week and logging food on at least half of days.

The file doesn't have your weights, calories, TDEE, dates, body fat or measurements in it. It does say roughly how many weeks you've logged, and how many days a week you usually weigh in and log food. From the scores, someone who knows how trendline works could also make a rough guess at whether you eat more on days you don't log, and maybe at your weight, if it varies more from day to day than most people's.

trendline doesn't send it anywhere, and there's nowhere to send it yet.

## Work on the code

```sh
git clone https://github.com/damwaingames/trendline-tui
cd trendline-tui
uv sync
uv run prek install
uv run pytest -n auto
```

The calculations are in [trendline-core](https://github.com/damwaingames/trendline-core), a C library that uv installs for you. It's ready built for Linux, Mac and Windows on Intel or AMD, and for Linux and Mac on ARM. Anywhere else, installing trendline needs a C compiler.

Set `TRENDLINE_DATA_DIR` to a spare folder when you run your copy, so it doesn't open your real data.

### Version numbers

trendline uses [semantic versioning](https://semver.org). The version is set in `pyproject.toml`. After changing it, run `uv sync` and commit `uv.lock` too.

## Licence

[AGPL-3.0](LICENSE)
