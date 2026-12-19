from datetime import datetime
from pathlib import Path

from openpyxl import Workbook


def workbook(path: Path, sheets: dict[str, list[list]]) -> Path:
    book = Workbook()
    del book["Sheet"]
    for title, rows in sheets.items():
        sheet = book.create_sheet(title)
        for row in rows:
            sheet.append(row)
    book.save(path)
    return path


def day(number: int) -> datetime:
    return datetime(2026, 1, number)


def macrofactor(path: Path, weights: list[list], food: list[list]) -> Path:
    return workbook(
        path,
        {
            "Calories & Macros": [
                ["Date", "Calories (kcal)", "Fat (g)", "Carbs (g)", "Protein (g)"],
                *food,
            ],
            "Micronutrients": [
                ["Date", "Alcohol (g)", "B12, Cobalamin (mcg)", "Fiber (g)"],
                [day(1), 5, 2.4, 30],
                [day(2), None, 2.4, None],
            ],
            "Scale Weight": [["Date", "Weight (kg)", "Fat Percent"], *weights],
            "Weight Trend": [["Date", "Trend Weight (kg)"], [day(1), 55]],
            "Expenditure": [["Date", "Expenditure"], [day(1), 5555]],
        },
    )
