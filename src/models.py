import re
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

EXPENSE_CATEGORIES = [
    "Food",
    "Transport",
    "Books & Study",
    "Entertainment",
    "Utilities",
    "Shopping",
    "Health",
    "Other",
]
CATEGORIES = EXPENSE_CATEGORIES
INCOME_CATEGORIES = [
    "Pocket Money",
    "Internship / Salary",
    "Freelance",
    "Scholarship",
    "Gift / Refund",
    "Other Income",
]


def normalize_category(raw: str, entry_type: str = "expense") -> str:
    """Map a free-form category or description to a supported category."""
    normalized_type = entry_type.strip().lower()
    if normalized_type not in {"expense", "income"}:
        raise ValueError("entry_type must be 'expense' or 'income'")

    text = re.sub(r"[^a-z0-9]+", " ", raw.lower()).strip()
    categories = EXPENSE_CATEGORIES if normalized_type == "expense" else INCOME_CATEGORIES
    for category in categories:
        if text == re.sub(r"[^a-z0-9]+", " ", category.lower()).strip():
            return category

    if normalized_type == "income":
        mappings = (
            (("pocket money", "allowance", "parents", "parent"), "Pocket Money"),
            (("internship", "salary", "paycheck", "wages", "job"), "Internship / Salary"),
            (("freelance", "tutoring", "tutor", "gig", "client work"), "Freelance"),
            (("scholarship", "stipend", "grant"), "Scholarship"),
            (("refund", "reimbursement", "gift", "returned"), "Gift / Refund"),
        )
        fallback = "Other Income"
    else:
        mappings = (
            (("lunch", "dinner", "breakfast", "snack", "food", "meal", "cafe", "restaurant"), "Food"),
            (("uber", "taxi", "bus", "train", "metro", "auto", "cab", "transport", "ride"), "Transport"),
            (("textbook", "book", "notebook", "stationery", "course", "study", "tuition"), "Books & Study"),
            (("movie", "game", "concert", "entertainment", "netflix", "spotify"), "Entertainment"),
            (("electricity", "water bill", "internet", "phone bill", "utility", "utilities"), "Utilities"),
            (("shopping", "clothes", "clothing", "online order"), "Shopping"),
            (("doctor", "medicine", "medical", "health", "pharmacy"), "Health"),
        )
        fallback = "Other"

    for terms, category in mappings:
        if any(term in text for term in terms):
            return category
    return fallback


class ExpenseRecord(BaseModel):
    id: str
    date: date
    entry_type: Literal["expense", "income"] = "expense"
    amount: float = Field(gt=0)
    currency: str = "INR"
    category: str
    vendor: str = "Unknown"
    description: str
    source: Literal["text", "receipt_image"]


TransactionRecord = ExpenseRecord


class BudgetStatus(BaseModel):
    week_start: date
    week_end: date
    weekly_limit: float
    weekly_spent: float
    weekly_income: float
    net_balance: float
    remaining: float
    over_by: float
    percent_used: float
    status: Literal["ok", "warning", "exceeded"]
    message: str


class WeeklyReport(BaseModel):
    week_start: date
    week_end: date
    total_income: float
    total_expense: float
    net_balance: float
    savings_rate: float
    income_count: int
    expense_count: int
    income_by_category: dict[str, float]
    expense_by_category: dict[str, float]
    budget_status: BudgetStatus
    summary_text: str


class AgentTraceStep(BaseModel):
    step_number: int
    phase: str
    detail: str
    data: dict[str, Any] = Field(default_factory=dict)


class AgentResult(BaseModel):
    success: bool
    mode: Literal["gemini", "openai", "demo"]
    intent: Literal["log_transaction", "weekly_report"]
    expense: ExpenseRecord | None = None
    budget_status: BudgetStatus | None = None
    weekly_report: WeeklyReport | None = None
    reply: str
    trace: list[AgentTraceStep] = Field(default_factory=list)
    error: str | None = None
