import secrets
from datetime import date, datetime, timedelta
from typing import Literal

import pandas as pd

from .models import BudgetStatus, ExpenseRecord, WeeklyReport, normalize_category
from .storage import (
    DEFAULT_CSV_PATH,
    CsvPath,
    append_expense,
    get_week_bounds,
    get_weekly_financial_summary,
    load_expenses,
)


def _resolve_date(value: date | datetime | str | None) -> date:
    if value is None:
        return date.today()
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value

    normalized = value.strip().lower()
    today = date.today()
    if normalized == "today":
        return today
    if normalized == "yesterday":
        return today - timedelta(days=1)
    return date.fromisoformat(normalized)


def _new_id(entry_type: Literal["expense", "income"], csv_path: CsvPath) -> str:
    prefix = "INC" if entry_type == "income" else "EXP"
    existing_ids = set(load_expenses(csv_path)["id"].dropna().astype(str))
    while True:
        record_id = f"{prefix}-{secrets.randbelow(1_000_000):06d}"
        if record_id not in existing_ids:
            return record_id


def log_expense(
    amount: float,
    category: str,
    vendor: str = "Unknown",
    expense_date: date | datetime | str | None = None,
    description: str = "",
    source: Literal["text", "receipt_image"] = "text",
    entry_type: Literal["expense", "income"] = "expense",
    csv_path: CsvPath = DEFAULT_CSV_PATH,
) -> dict[str, str | float]:
    normalized_type = entry_type.strip().lower()
    if normalized_type == "income":
        transaction_type: Literal["expense", "income"] = "income"
    elif normalized_type == "expense":
        transaction_type = "expense"
    else:
        raise ValueError("entry_type must be 'expense' or 'income'")
    record = ExpenseRecord(
        id=_new_id(transaction_type, csv_path),
        date=_resolve_date(expense_date),
        entry_type=transaction_type,
        amount=amount,
        category=normalize_category(category, transaction_type),
        vendor=vendor,
        description=description,
        source=source,
    )
    append_expense(record, csv_path)
    return record.model_dump(mode="json")


log_transaction = log_expense


def check_weekly_budget(
    weekly_limit: float = 2000.0,
    reference_date: date | datetime | str | None = None,
    csv_path: CsvPath = DEFAULT_CSV_PATH,
) -> dict[str, str | float]:
    if weekly_limit <= 0:
        raise ValueError("weekly_limit must be greater than zero")

    reference_day = _resolve_date(reference_date)
    summary = get_weekly_financial_summary(csv_path, reference_day)
    weekly_spent = float(summary["total_expense"])
    weekly_income = float(summary["total_income"])
    percent_used = weekly_spent / weekly_limit * 100
    over_by = max(weekly_spent - weekly_limit, 0)
    remaining = max(weekly_limit - weekly_spent, 0)

    if weekly_spent > weekly_limit:
        status = "exceeded"
        message = (
            f"ALERT: Weekly expenses are ₹{over_by:,.2f} over the "
            f"₹{weekly_limit:,.2f} budget."
        )
    elif percent_used >= 80:
        status = "warning"
        message = (
            f"WARNING: ₹{weekly_spent:,.2f} of the ₹{weekly_limit:,.2f} "
            "weekly expense budget has been used."
        )
    else:
        status = "ok"
        message = (
            f"OK: ₹{weekly_spent:,.2f} of the ₹{weekly_limit:,.2f} "
            "weekly expense budget has been used."
        )

    week_start, week_end = get_week_bounds(reference_day)
    budget = BudgetStatus(
        week_start=week_start,
        week_end=week_end,
        weekly_limit=weekly_limit,
        weekly_spent=weekly_spent,
        weekly_income=weekly_income,
        net_balance=float(summary["net_balance"]),
        remaining=remaining,
        over_by=over_by,
        percent_used=percent_used,
        status=status,
        message=message,
    )
    return budget.model_dump(mode="json")


def generate_weekly_report(
    weekly_limit: float = 2000.0,
    reference_date: date | datetime | str | None = None,
    csv_path: CsvPath = DEFAULT_CSV_PATH,
) -> dict[str, object]:
    reference_day = _resolve_date(reference_date)
    summary = get_weekly_financial_summary(csv_path, reference_day)
    budget = BudgetStatus.model_validate(
        check_weekly_budget(weekly_limit, reference_day, csv_path)
    )

    total_income = float(summary["total_income"])
    total_expense = float(summary["total_expense"])
    net_balance = float(summary["net_balance"])
    savings_rate = net_balance / total_income * 100 if total_income else 0.0
    income_categories = summary["income_by_category"]
    expense_categories = summary["expense_by_category"]
    top_income = (
        max(income_categories.items(), key=lambda item: item[1])
        if income_categories
        else None
    )
    top_expense = (
        max(expense_categories.items(), key=lambda item: item[1])
        if expense_categories
        else None
    )
    income_text = (
        f"{top_income[0]} (₹{top_income[1]:,.2f})"
        if top_income
        else "none recorded"
    )
    expense_text = (
        f"{top_expense[0]} (₹{top_expense[1]:,.2f})"
        if top_expense
        else "none recorded"
    )
    week_start, week_end = get_week_bounds(reference_day)
    summary_text = (
        f"From {week_start.isoformat()} to {week_end.isoformat()}, you received "
        f"₹{total_income:,.2f} across {summary['income_count']} income entries "
        f"and spent ₹{total_expense:,.2f} across {summary['expense_count']} "
        f"expenses. Your net balance is ₹{net_balance:,.2f} and your savings "
        f"rate is {savings_rate:.1f}%. Top income category: {income_text}. "
        f"Top expense category: {expense_text}. {budget.message}"
    )
    report = WeeklyReport(
        week_start=week_start,
        week_end=week_end,
        total_income=total_income,
        total_expense=total_expense,
        net_balance=net_balance,
        savings_rate=savings_rate,
        income_count=int(summary["income_count"]),
        expense_count=int(summary["expense_count"]),
        income_by_category=income_categories,
        expense_by_category=expense_categories,
        budget_status=budget,
        summary_text=summary_text,
    )
    return report.model_dump(mode="json")


def get_recent_expenses(
    limit: int = 5,
    csv_path: CsvPath = DEFAULT_CSV_PATH,
) -> list[dict[str, object]]:
    if limit < 0:
        raise ValueError("limit must not be negative")
    frame = load_expenses(csv_path)
    expenses = frame.loc[frame["entry_type"].eq("expense")].copy()
    expenses["_date_sort"] = pd.to_datetime(expenses["date"], errors="coerce")
    expenses = expenses.sort_values("_date_sort", ascending=False, na_position="last")
    recent = expenses.drop(columns="_date_sort").head(limit)
    records: list[dict[str, object]] = []
    for row in recent.to_dict(orient="records"):
        row["amount"] = None if pd.isna(row["amount"]) else float(row["amount"])
        records.append(row)
    return records


def seed_demo_expenses(
    csv_path: CsvPath = DEFAULT_CSV_PATH,
) -> list[dict[str, str | float]]:
    today = date.today()
    demo_entries = [
        (5000, "Pocket money", "Parents", "Pocket money for the week", "income"),
        (500, "Tutoring", "Student", "Tutoring session", "income"),
        (250, "Lunch", "Campus cafe", "Lunch", "expense"),
        (600, "Textbook", "Bookstore", "Course textbook", "expense"),
        (600, "Uber", "Uber", "Ride to campus", "expense"),
    ]
    return [
        log_expense(
            amount=amount,
            category=category,
            vendor=vendor,
            expense_date=today,
            description=description,
            entry_type=entry_type,
            csv_path=csv_path,
        )
        for amount, category, vendor, description, entry_type in demo_entries
    ]
