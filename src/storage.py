import csv
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import TypeAlias

import pandas as pd

from .models import ExpenseRecord

DEFAULT_CSV_PATH = Path("data") / "transactions.csv"
CSV_COLUMNS = [
    "id",
    "date",
    "entry_type",
    "amount",
    "currency",
    "category",
    "vendor",
    "description",
    "source",
]

CsvPath: TypeAlias = str | Path
ReferenceDate: TypeAlias = date | datetime | str


def ensure_csv_exists(csv_path: CsvPath = DEFAULT_CSV_PATH) -> None:
    path = Path(csv_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.stat().st_size == 0:
        with path.open("w", encoding="utf-8", newline="") as csv_file:
            writer = csv.writer(csv_file)
            writer.writerow(CSV_COLUMNS)


def load_expenses(csv_path: CsvPath = DEFAULT_CSV_PATH) -> pd.DataFrame:
    ensure_csv_exists(csv_path)
    frame = pd.read_csv(csv_path, encoding="utf-8")
    if "entry_type" not in frame.columns:
        frame["entry_type"] = "expense"

    frame = frame.reindex(columns=CSV_COLUMNS)
    frame["entry_type"] = (
        frame["entry_type"].fillna("").astype(str).str.strip().replace("", "expense")
    )
    frame["amount"] = pd.to_numeric(frame["amount"], errors="coerce")
    return frame


load_transactions = load_expenses


def append_expense(
    expense: ExpenseRecord,
    csv_path: CsvPath = DEFAULT_CSV_PATH,
) -> None:
    record = ExpenseRecord.model_validate(expense)
    ensure_csv_exists(csv_path)
    path = Path(csv_path)
    with path.open("r", encoding="utf-8", newline="") as csv_file:
        existing_columns = next(csv.reader(csv_file), [])
    if existing_columns != CSV_COLUMNS:
        load_expenses(path).to_csv(path, index=False, encoding="utf-8")
    with path.open("a", encoding="utf-8", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=CSV_COLUMNS)
        writer.writerow(record.model_dump(mode="json"))


append_transaction = append_expense


def get_week_bounds(reference_date: ReferenceDate) -> tuple[date, date]:
    if isinstance(reference_date, datetime):
        reference_day = reference_date.date()
    elif isinstance(reference_date, date):
        reference_day = reference_date
    else:
        reference_day = date.fromisoformat(reference_date)
    week_start = reference_day - timedelta(days=reference_day.weekday())
    return week_start, week_start + timedelta(days=6)


def _get_weekly_entries(
    frame: pd.DataFrame,
    reference_date: ReferenceDate,
    entry_type: str,
) -> pd.DataFrame:
    week_start, week_end = get_week_bounds(reference_date)
    dates = pd.to_datetime(frame["date"], errors="coerce").dt.date
    mask = (
        frame["entry_type"].eq(entry_type)
        & dates.ge(week_start)
        & dates.le(week_end)
    )
    return frame.loc[mask]


def calculate_weekly_spend(
    csv_path: CsvPath = DEFAULT_CSV_PATH,
    reference_date: ReferenceDate | None = None,
) -> float:
    reference_date = reference_date or date.today()
    entries = _get_weekly_entries(load_expenses(csv_path), reference_date, "expense")
    return float(entries["amount"].sum())


def calculate_weekly_income(
    csv_path: CsvPath = DEFAULT_CSV_PATH,
    reference_date: ReferenceDate | None = None,
) -> float:
    reference_date = reference_date or date.today()
    entries = _get_weekly_entries(load_expenses(csv_path), reference_date, "income")
    return float(entries["amount"].sum())


def get_category_breakdown(
    csv_path: CsvPath = DEFAULT_CSV_PATH,
    reference_date: ReferenceDate | None = None,
    entry_type: str = "expense",
) -> dict[str, float]:
    if entry_type not in {"expense", "income"}:
        raise ValueError("entry_type must be 'expense' or 'income'")
    reference_date = reference_date or date.today()
    entries = _get_weekly_entries(load_expenses(csv_path), reference_date, entry_type)
    totals = entries.groupby("category")["amount"].sum()
    return {str(category): float(amount) for category, amount in totals.items()}


def get_weekly_financial_summary(
    csv_path: CsvPath = DEFAULT_CSV_PATH,
    reference_date: ReferenceDate | None = None,
) -> dict[str, date | float | int | dict[str, float]]:
    reference_date = reference_date or date.today()
    frame = load_expenses(csv_path)
    week_start, week_end = get_week_bounds(reference_date)
    expenses = _get_weekly_entries(frame, reference_date, "expense")
    income = _get_weekly_entries(frame, reference_date, "income")
    total_expense = float(expenses["amount"].sum())
    total_income = float(income["amount"].sum())
    expense_categories = expenses.groupby("category")["amount"].sum()
    income_categories = income.groupby("category")["amount"].sum()

    return {
        "week_start": week_start,
        "week_end": week_end,
        "total_income": total_income,
        "total_expense": total_expense,
        "net_balance": total_income - total_expense,
        "income_count": len(income),
        "expense_count": len(expenses),
        "income_by_category": {
            str(category): float(amount)
            for category, amount in income_categories.items()
        },
        "expense_by_category": {
            str(category): float(amount)
            for category, amount in expense_categories.items()
        },
    }


def export_to_excel_bytes(csv_path: CsvPath = DEFAULT_CSV_PATH) -> bytes:
    frame = load_expenses(csv_path)
    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        frame.to_excel(writer, sheet_name="Transactions", index=False)
    return output.getvalue()


def reset_expenses(csv_path: CsvPath = DEFAULT_CSV_PATH) -> None:
    path = Path(csv_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(CSV_COLUMNS)
