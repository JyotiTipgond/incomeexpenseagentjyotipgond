import os

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from src.agent import ExpenseTrackerAgent
from src.storage import (
    DEFAULT_CSV_PATH,
    export_to_excel_bytes,
    get_weekly_financial_summary,
    load_expenses,
    reset_expenses,
)
from src.tools import check_weekly_budget, generate_weekly_report, seed_demo_expenses

load_dotenv()

st.set_page_config(
    page_title="Personal Income & Expense Tracker",
    page_icon="💰",
    layout="wide",
)

st.markdown(
    """
    <style>
    [data-testid="stMetric"] {
        background: #ffffff;
        border: 1px solid #e6eaf0;
        border-radius: 12px;
        padding: 14px 16px;
        box-shadow: 0 2px 8px rgba(20, 35, 60, 0.05);
    }
    [data-testid="stMetricValue"] {
        font-size: 1.45rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def format_inr(amount: float) -> str:
    return f"₹{float(amount):,.2f}"


def run_agent(agent: ExpenseTrackerAgent, message: str, receipt_image=None) -> None:
    st.session_state["last_agent_result"] = agent.process(
        message,
        receipt_image=receipt_image,
    )
    st.rerun()


def render_category_chart(title: str, category_totals: dict[str, float]) -> None:
    st.subheader(title)
    if category_totals:
        chart_data = pd.DataFrame(
            [
                {"Category": category, "Amount": amount}
                for category, amount in category_totals.items()
            ]
        )
        st.bar_chart(chart_data, x="Category", y="Amount", width="stretch")
    else:
        st.caption("No entries recorded for this week yet.")


st.title("💰 Personal Income & Expense Tracker")
st.caption("A beginner-friendly AI assistant for tracking student finances.")

with st.sidebar:
    st.header("⚙️ Settings")
    mode_label = st.selectbox(
        "AI Extraction Mode",
        [
            "Demo (No API Key)",
            "Gemini (Google AI)",
            "OpenAI",
        ],
    )
    provider_by_label = {
        "Demo (No API Key)": "demo",
        "Gemini (Google AI)": "gemini",
        "OpenAI": "openai",
    }
    provider = provider_by_label[mode_label]
    api_key = None
    model = None

    if provider == "gemini":
        api_key = st.text_input(
            "Gemini API Key",
            value=os.getenv("GEMINI_API_KEY", ""),
            type="password",
            help="Your key stays in this local app session.",
        )
        model = st.text_input(
            "Gemini Model",
            value=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        )
    elif provider == "openai":
        api_key = st.text_input(
            "OpenAI API Key",
            value=os.getenv("OPENAI_API_KEY", ""),
            type="password",
            help="Your key stays in this local app session.",
        )

    weekly_limit = st.number_input(
        "Weekly Expense Budget (₹)",
        min_value=1.0,
        value=2000.0,
        step=100.0,
        format="%.0f",
    )

    st.divider()
    st.subheader("🎓 Classroom Demo")
    if st.button(
        "Load Sample Week (₹5,500 In / ₹1,450 Out)",
        width="stretch",
        help="Replaces the current sheet with five classroom sample transactions.",
    ):
        reset_expenses(DEFAULT_CSV_PATH)
        seed_demo_expenses(DEFAULT_CSV_PATH)
        st.session_state["last_agent_result"] = None
        st.session_state["dashboard_notice"] = (
            "Sample week loaded: ₹5,500 income and ₹1,450 expenses."
        )
        st.rerun()
    if st.button("Reset Sheet", width="stretch"):
        reset_expenses(DEFAULT_CSV_PATH)
        st.session_state["last_agent_result"] = None
        st.session_state["dashboard_notice"] = "The transaction sheet has been reset."
        st.rerun()
    if st.session_state.get("dashboard_notice"):
        st.success(st.session_state["dashboard_notice"])

    st.divider()
    st.info(
        "**How the agent works**\n\n"
        "1. **Information Extraction** reads a message or receipt.\n"
        "2. **Intent Routing** chooses transaction logging or a weekly report.\n"
        "3. **Conditional Budget Alerts** compare weekly expenses—not income—to your limit."
    )

agent = ExpenseTrackerAgent(
    csv_path=DEFAULT_CSV_PATH,
    weekly_limit=weekly_limit,
    provider=provider,
    api_key=api_key or None,
    model=model or None,
)

expenses_frame = load_expenses(DEFAULT_CSV_PATH)
weekly_summary = get_weekly_financial_summary(DEFAULT_CSV_PATH)
budget_status = check_weekly_budget(
    weekly_limit=weekly_limit,
    csv_path=DEFAULT_CSV_PATH,
)
weekly_spent = float(weekly_summary["total_expense"])
weekly_income = float(weekly_summary["total_income"])
net_balance = float(weekly_summary["net_balance"])
percent_used = float(budget_status["percent_used"])

if budget_status["status"] == "exceeded":
    display_status = "🔴 Over Budget"
elif budget_status["status"] == "warning":
    display_status = "🟡 Near Limit (≥80%)"
else:
    display_status = "🟢 On Track"

st.subheader(
    f"Weekly Overview · {weekly_summary['week_start']} to {weekly_summary['week_end']}"
)
kpi_columns = st.columns(5)
kpi_columns[0].metric("Weekly Income", format_inr(weekly_income))
kpi_columns[1].metric("Weekly Expenses", format_inr(weekly_spent))
kpi_columns[2].metric("Net Balance", format_inr(net_balance))
kpi_columns[3].metric("Expense Budget", format_inr(weekly_limit))
kpi_columns[4].metric("Budget Status", display_status)

st.progress(min(max(percent_used / 100, 0.0), 1.0))
st.caption(
    f"{format_inr(weekly_spent)} spent of {format_inr(weekly_limit)} "
    f"({percent_used:.1f}% used)"
)
if budget_status["status"] == "exceeded":
    st.error(budget_status["message"])
elif budget_status["status"] == "warning":
    st.warning(budget_status["message"])

left_column, right_column = st.columns([1.15, 0.85], gap="large")

with left_column:
    st.subheader("Send Message or Receipt to Agent")
    message_tab, receipt_tab = st.tabs(
        ["💬 Natural Language", "📸 Receipt Photo"]
    )

    with message_tab:
        sample_rows = [
            (
                "Spent ₹250 on lunch at Cafe Spice",
                "Received ₹5000 pocket money from Parents",
            ),
            (
                "Earned ₹1500 from freelance tutoring",
                "Paid Rs 180 for Uber to college",
            ),
        ]
        for row_number, messages in enumerate(sample_rows):
            sample_columns = st.columns(2)
            for column, message in zip(sample_columns, messages):
                if column.button(
                    message,
                    key=f"sample_{row_number}_{message}",
                    width="stretch",
                ):
                    run_agent(agent, message)

        if st.button(
            "📊 Ask Agent: Give Me My Weekly Report",
            width="stretch",
        ):
            run_agent(agent, "Give me my weekly report")

        with st.form("natural_language_form"):
            user_message = st.text_input(
                "Describe an income or expense",
                placeholder="For example: Spent ₹250 on lunch",
            )
            submitted = st.form_submit_button("Send to Agent")
        if submitted and user_message.strip():
            run_agent(agent, user_message.strip())

    with receipt_tab:
        uploaded_receipt = st.file_uploader(
            "Choose a receipt image",
            type=["png", "jpg", "jpeg"],
            accept_multiple_files=False,
        )
        if uploaded_receipt is not None:
            st.image(
                uploaded_receipt.getvalue(),
                caption=uploaded_receipt.name,
                width="stretch",
            )
        receipt_note = st.text_input(
            "Optional note",
            placeholder="For example: Lunch with classmates",
        )
        if st.button(
            "Scan & Log Receipt",
            disabled=uploaded_receipt is None,
            width="stretch",
        ):
            run_agent(
                agent,
                receipt_note.strip() or "Please read and log this receipt.",
                receipt_image=uploaded_receipt,
            )

with right_column:
    st.subheader("🧠 Live Agent Trace")
    last_result = st.session_state.get("last_agent_result")
    if last_result is None:
        st.info("Send a message or receipt to see the agent's steps here.")
    else:
        if last_result.success:
            st.success(last_result.reply)
        else:
            st.error(last_result.reply)
        for step in last_result.trace:
            with st.expander(
                f"Step {step.step_number}: {step.phase}",
                expanded=step.step_number == 1,
            ):
                st.write(step.detail)
                st.json(step.data)

st.divider()
transactions_tab, charts_tab, report_tab = st.tabs(
    [
        "📄 Transactions Log (CSV)",
        "📊 Income vs. Expense",
        "📝 Weekly Report",
    ]
)

with transactions_tab:
    filter_choice = st.radio(
        "Show transactions",
        ["All", "Expenses", "Income"],
        horizontal=True,
    )
    if filter_choice == "Expenses":
        displayed_frame = expenses_frame.loc[
            expenses_frame["entry_type"].eq("expense")
        ].copy()
    elif filter_choice == "Income":
        displayed_frame = expenses_frame.loc[
            expenses_frame["entry_type"].eq("income")
        ].copy()
    else:
        displayed_frame = expenses_frame.copy()

    displayed_frame["_sort_date"] = pd.to_datetime(
        displayed_frame["date"], errors="coerce"
    )
    displayed_frame = (
        displayed_frame.sort_values("_sort_date", ascending=False, na_position="last")
        .drop(columns="_sort_date")
        .reset_index(drop=True)
    )
    st.dataframe(
        displayed_frame,
        width="stretch",
        hide_index=True,
        height=320,
    )
    download_columns = st.columns(2)
    download_columns[0].download_button(
        "Download CSV",
        data=displayed_frame.to_csv(index=False).encode("utf-8-sig"),
        file_name="transactions.csv",
        mime="text/csv",
        width="stretch",
    )
    download_columns[1].download_button(
        "Download Excel (.xlsx)",
        data=export_to_excel_bytes(DEFAULT_CSV_PATH),
        file_name="transactions.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        width="stretch",
    )

with charts_tab:
    comparison_data = pd.DataFrame(
        [
            {"Type": "Income", "Amount": weekly_income},
            {"Type": "Expenses", "Amount": weekly_spent},
        ]
    )
    st.subheader("Weekly Income vs. Expenses")
    st.bar_chart(
        comparison_data,
        x="Type",
        y="Amount",
        width="stretch",
    )
    chart_columns = st.columns(2)
    with chart_columns[0]:
        render_category_chart(
            "Expense Categories",
            weekly_summary["expense_by_category"],
        )
    with chart_columns[1]:
        render_category_chart(
            "Income Sources",
            weekly_summary["income_by_category"],
        )

with report_tab:
    st.subheader("Your Weekly Financial Summary")
    if st.button("Generate Weekly Report", key="bottom_weekly_report"):
        run_agent(agent, "Give me my weekly report")

    weekly_report = generate_weekly_report(
        weekly_limit=weekly_limit,
        csv_path=DEFAULT_CSV_PATH,
    )
    st.info(weekly_report["summary_text"])
