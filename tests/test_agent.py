from datetime import date, timedelta
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import load_workbook

from src.agent import ExpenseTrackerAgent
from src.models import ExpenseRecord
from src.storage import (
    append_expense,
    export_to_excel_bytes,
    load_expenses,
)
from src.tools import (
    check_weekly_budget,
    log_expense,
    seed_demo_expenses,
)


@pytest.fixture
def agent(tmp_path: Path) -> ExpenseTrackerAgent:
    return ExpenseTrackerAgent(
        csv_path=tmp_path / "transactions.csv",
        weekly_limit=2000.0,
        provider="demo",
    )


@pytest.mark.parametrize(
    ("message", "amount", "category", "vendor", "expected_date"),
    [
        (
            "Spent ₹250 on lunch at Cafe Spice",
            250,
            "Food",
            "Cafe Spice",
            date.today(),
        ),
        (
            "Paid Rs. 180 for Uber to college",
            180,
            "Transport",
            "Unknown",
            date.today(),
        ),
        (
            "Bought textbook 650 at Campus Bookshop yesterday",
            650,
            "Books & Study",
            "Campus Bookshop",
            date.today() - timedelta(days=1),
        ),
    ],
)
def test_demo_extracts_natural_language_expenses(
    agent: ExpenseTrackerAgent,
    message: str,
    amount: float,
    category: str,
    vendor: str,
    expected_date: date,
) -> None:
    result = agent.process(message)

    assert result.success
    assert result.intent == "log_transaction"
    assert result.expense is not None
    assert result.expense.entry_type == "expense"
    assert result.expense.amount == amount
    assert result.expense.category == category
    assert result.expense.vendor == vendor
    assert result.expense.date == expected_date
    assert result.expense.source == "text"
    assert [step.phase for step in result.trace] == [
        "Input Analysis",
        "Information Extraction",
        "Tool Call: log_transaction",
        "Tool Call: check_weekly_budget",
        "Conditional Logic & Alert",
    ]


def test_income_updates_balance_without_counting_as_spend(
    agent: ExpenseTrackerAgent,
) -> None:
    pocket_money = agent.process("Received ₹5000 pocket money from Parents")
    freelance_income = agent.process("Earned ₹1500 from freelance tutoring")

    assert pocket_money.success and pocket_money.expense is not None
    assert freelance_income.success and freelance_income.expense is not None
    assert pocket_money.expense.entry_type == "income"
    assert pocket_money.expense.category == "Pocket Money"
    assert freelance_income.expense.entry_type == "income"
    assert freelance_income.expense.category == "Freelance"

    budget = check_weekly_budget(
        weekly_limit=2000.0,
        csv_path=agent.csv_path,
    )
    assert budget["weekly_income"] == 6500.0
    assert budget["weekly_spent"] == 0.0
    assert budget["net_balance"] == 6500.0
    assert budget["status"] == "ok"


def test_csv_persistence_legacy_compatibility_and_excel_export(
    tmp_path: Path,
) -> None:
    csv_path = tmp_path / "legacy.csv"
    csv_path.write_text(
        "id,date,amount,currency,category,vendor,description,source\n"
        "OLD-1,2026-12-17,25,INR,Food,Cafe,Tea,text\n",
        encoding="utf-8",
    )

    loaded_legacy = load_expenses(csv_path)
    assert loaded_legacy.loc[0, "entry_type"] == "expense"

    record = ExpenseRecord(
        id="INC-000001",
        date=date.today(),
        entry_type="income",
        amount=5000,
        category="Pocket Money",
        vendor="Parents",
        description="Pocket money",
        source="text",
    )
    append_expense(record, csv_path)

    persisted = load_expenses(csv_path)
    assert list(persisted.columns) == [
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
    assert persisted["entry_type"].tolist() == ["expense", "income"]
    assert persisted["amount"].tolist() == [25, 5000]

    workbook = load_workbook(BytesIO(export_to_excel_bytes(csv_path)), read_only=True)
    assert workbook.sheetnames == ["Transactions"]
    assert workbook["Transactions"].max_row == 3


@pytest.mark.parametrize(
    ("spent", "expected_status", "expected_over_by"),
    [
        (1599, "ok", 0.0),
        (1600, "warning", 0.0),
        (2000, "warning", 0.0),
        (2250, "exceeded", 250.0),
    ],
)
def test_budget_status_thresholds(
    tmp_path: Path,
    spent: float,
    expected_status: str,
    expected_over_by: float,
) -> None:
    csv_path = tmp_path / f"spent-{spent}.csv"
    log_expense(
        amount=spent,
        category="Shopping",
        expense_date=date.today(),
        csv_path=csv_path,
    )

    budget = check_weekly_budget(weekly_limit=2000.0, csv_path=csv_path)

    assert budget["status"] == expected_status
    assert budget["over_by"] == expected_over_by


@pytest.mark.parametrize(
    "question",
    [
        "Give me my weekly report",
        "How much did I spend and earn this week?",
    ],
)
def test_weekly_report_intent_and_trace(
    agent: ExpenseTrackerAgent,
    question: str,
) -> None:
    agent.process("Received ₹5000 pocket money from Parents")
    agent.process("Spent ₹250 on lunch at Cafe Spice")

    result = agent.process(question)

    assert result.success
    assert result.intent == "weekly_report"
    assert result.weekly_report is not None
    assert result.weekly_report.total_income == 5000
    assert result.weekly_report.total_expense == 250
    assert result.weekly_report.net_balance == 4750
    assert result.weekly_report.income_count == 1
    assert result.weekly_report.expense_count == 1
    assert "received" in result.reply.lower()
    assert "spent" in result.reply.lower()
    assert all(
        amount in result.reply
        for amount in ("5,000.00", "250.00", "4,750.00")
    )
    assert [step.phase for step in result.trace] == [
        "Input Analysis",
        "Intent Routing",
        "Tool Call: generate_weekly_report",
        "Natural Language Report",
    ]


def test_sample_receipts_empty_inputs_and_demo_seed(tmp_path: Path) -> None:
    project_root = Path(__file__).resolve().parents[1]
    receipt_directory = project_root / "sample_receipts"
    agent = ExpenseTrackerAgent(
        csv_path=tmp_path / "receipts.csv",
        provider="demo",
    )

    lunch = agent.process(
        "Read this receipt",
        receipt_image=receipt_directory / "lunch_receipt.png",
    )
    bookstore = agent.process(
        "Read this receipt",
        receipt_image=receipt_directory / "bookstore_receipt.png",
    )

    assert lunch.success and lunch.expense is not None
    assert lunch.expense.amount == 250
    assert lunch.expense.category == "Food"
    assert lunch.expense.source == "receipt_image"
    assert bookstore.success and bookstore.expense is not None
    assert bookstore.expense.amount == 850
    assert bookstore.expense.category == "Books & Study"
    assert bookstore.expense.source == "receipt_image"

    for empty_input in ("", "I bought something"):
        result = agent.process(empty_input)
        assert not result.success
        assert result.error
        assert result.intent == "log_transaction"

    demo_path = tmp_path / "demo-week.csv"
    seeded = seed_demo_expenses(demo_path)
    assert len(seeded) == 5
    seeded_frame = load_expenses(demo_path)
    assert seeded_frame.loc[
        seeded_frame["entry_type"] == "income", "amount"
    ].sum() == 5500
    assert seeded_frame.loc[
        seeded_frame["entry_type"] == "expense", "amount"
    ].sum() == 1450
