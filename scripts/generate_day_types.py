
import csv
from datetime import date, timedelta
from pathlib import Path


# ---------------------------------------
# 1. Helper functions
# ---------------------------------------

def nth_weekday(year, month, weekday, n):
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def last_weekday(year, month, weekday):
    if month == 12:
        last = date(year, 12, 31)
    else:
        last = date(year, month + 1, 1) - timedelta(days=1)

    return last - timedelta(
        days=(last.weekday() - weekday) % 7
    )


# ---------------------------------------
# 2. Actual NYC holidays (2020-2026)
# ---------------------------------------

actual_holidays = set()

for year in range(2020, 2027):

    holidays = {
        date(year, 1, 1),              # New Year's Day
        nth_weekday(year, 1, 0, 3),    # MLK Day
        nth_weekday(year, 2, 0, 3),    # Presidents' Day
        last_weekday(year, 5, 0),      # Memorial Day
        date(year, 7, 4),              # Independence Day
        nth_weekday(year, 9, 0, 1),    # Labor Day
        nth_weekday(year, 10, 0, 2),   # Columbus Day
        nth_weekday(year, 11, 1, 1),   # Election Day
        date(year, 11, 11),            # Veterans Day
        nth_weekday(year, 11, 3, 4),   # Thanksgiving
        date(year, 12, 25)            # Christmas Day
    }

    # Juneteenth appears on the provided
    # NYC FISA calendars from 2023 onward.
    if year >= 2023:
        holidays.add(date(year, 6, 19))

    actual_holidays.update(holidays)


# ---------------------------------------
# 3. Observed NYC holidays
# Based on the provided FISA calendars
# ---------------------------------------

observed_holidays = {
    date(2020, 7, 3),     # Independence Day
    date(2021, 7, 5),     # Independence Day
    date(2021, 12, 24),   # Christmas Day
    date(2021, 12, 31),   # New Year's Day 2022
    date(2022, 12, 26),   # Christmas Day
    date(2023, 1, 2),     # New Year's Day
    date(2023, 11, 10),   # Veterans Day
    date(2026, 7, 3)      # Independence Day
}


# ---------------------------------------
# 4. Generate daily records
# ---------------------------------------

start_date = date(2020, 1, 1)
end_date = date(2026, 12, 31)

rows = []
current_date = start_date

while current_date <= end_date:

    if current_date in actual_holidays:
        holiday_type = "actual"
    elif current_date in observed_holidays:
        holiday_type = "observed"
    else:
        holiday_type = "none"

    is_holiday = holiday_type != "none"

    if is_holiday:
        day_type = "holiday"
    elif current_date.weekday() >= 5:
        day_type = "weekend"
    else:
        day_type = "weekday"

    rows.append({
        "date": current_date.isoformat(),
        "day_of_week": current_date.strftime("%A"),
        "day_type": day_type,
        "is_holiday": str(is_holiday).lower(),
        "holiday_type": holiday_type
    })

    current_date += timedelta(days=1)


# ---------------------------------------
# 5. Save CSV
# ---------------------------------------

output_file = (
    Path(__file__).resolve().parent.parent
    / "dbt"
    / "seeds"
    / "seed_day_types.csv"
)

output_file.parent.mkdir(parents=True, exist_ok=True)

with open(output_file, "w", newline="") as file:
    writer = csv.DictWriter(
        file,
        fieldnames=[
            "date",
            "day_of_week",
            "day_type",
            "is_holiday",
            "holiday_type"
        ]
    )

    writer.writeheader()
    writer.writerows(rows)


# ---------------------------------------
# 6. Validation
# ---------------------------------------

assert len(rows) == 2557
assert len({row["date"] for row in rows}) == 2557
assert not (actual_holidays & observed_holidays)

actual_count = sum(
    row["holiday_type"] == "actual"
    for row in rows
)

observed_count = sum(
    row["holiday_type"] == "observed"
    for row in rows
)

print(f"Created: {output_file}")
print(f"Total dates: {len(rows)}")
print(f"Actual holidays: {actual_count}")
print(f"Observed holidays: {observed_count}")
print("Validation passed!")
