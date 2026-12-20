# trendline

A terminal app that turns your weigh-ins and daily food totals into a trend weight, a TDEE (the calories you burn in a day) and weekly calorie and macro targets.

Standard formulas guess your TDEE from averages, and for some people the guess is a long way out. trendline uses one only as a starting point. Once you have logged weight and food for a few weeks, your own data decides. It never asks for your sex or gender.

You still log meals in another app, such as MacroFactor. trendline only needs each day's totals. Everything stays in one file on your computer, with no account.

## Install

trendline needs Python 3.15. [uv](https://docs.astral.sh/uv/getting-started/installation/) is the easiest way to install it, because it downloads the right Python if you don't have it:

```sh
uv tool install git+https://github.com/damwaingames/trendline
```

To update it later, run `uv tool upgrade trendline`.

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

To keep it somewhere else, set `TRENDLINE_DATA_DIR` to another folder. To back everything up, copy `trendline.db`. `trendline export backup.csv` writes every entry to a CSV file that `import` can read, but leaves out settings, targets and breaks.

## Work on the code

```sh
git clone https://github.com/damwaingames/trendline
cd trendline
uv sync
uv run prek install
uv run pytest -n auto
```

Set `TRENDLINE_DATA_DIR` to a spare folder when you run your copy, so it doesn't open your real data.

### Version numbers

trendline uses [semantic versioning](https://semver.org). The version is set in `pyproject.toml`. After changing it, run `uv sync` and commit `uv.lock` too.

## Licence

[AGPL-3.0](LICENSE)
