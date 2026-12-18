import os
from io import BytesIO
from pathlib import Path
from typing import Literal

import pandas as pd
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse

from src.agent import ExpenseTrackerAgent
from src.storage import DEFAULT_CSV_PATH, load_expenses, reset_expenses
from src.tools import seed_demo_expenses

CSV_PATH = Path("/tmp/transactions.csv") if os.getenv("VERCEL") else DEFAULT_CSV_PATH
MAX_RECEIPT_BYTES = 8 * 1024 * 1024

app = FastAPI(title="Personal Income & Expense Tracker")

HTML_PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="theme-color" content="#f5f7fb">
  <title>Personal Income &amp; Expense Tracker</title>
  <style>
    :root { color-scheme: light; font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; color: #172033; background: #f5f7fb; }
    * { box-sizing: border-box; }
    body { margin: 0; }
    main { max-width: 1080px; margin: 0 auto; padding: 32px 20px 56px; }
    header { margin-bottom: 24px; }
    h1 { margin: 0 0 8px; font-size: clamp(1.7rem, 5vw, 2.25rem); letter-spacing: -.04em; }
    h2 { margin: 0 0 16px; font-size: 1.15rem; }
    p { color: #61708a; }
    .subtitle { margin: 0; }
    .cards { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; margin: 22px 0; }
    .card, .panel { background: white; border: 1px solid #e3e8f0; border-radius: 16px; box-shadow: 0 4px 18px #1720330a; }
    .card { padding: 18px; }
    .card-label { color: #61708a; font-size: .9rem; }
    .card-value { display: block; margin-top: 8px; font-size: clamp(1.35rem, 4vw, 1.8rem); font-weight: 750; letter-spacing: -.03em; }
    .layout { display: grid; grid-template-columns: minmax(0, 1.1fr) minmax(300px, .9fr); gap: 18px; align-items: start; }
    .panel { padding: 22px; }
    label { display: block; margin: 16px 0 7px; color: #36435a; font-size: .92rem; font-weight: 650; }
    input, select, button { font: inherit; }
    input[type="text"], input[type="file"], select { width: 100%; padding: 11px 12px; border: 1px solid #ccd5e2; border-radius: 10px; background: white; color: #172033; }
    input[type="file"] { padding: 9px; }
    button { border: 0; border-radius: 10px; padding: 11px 15px; background: #315ee8; color: white; font-weight: 700; cursor: pointer; }
    button:hover { background: #244bc4; }
    button:disabled { opacity: .6; cursor: wait; }
    .button-row { display: flex; flex-wrap: wrap; gap: 9px; margin-top: 17px; }
    .button-row .secondary { background: #edf1f8; color: #24324a; }
    .button-row .secondary:hover { background: #e0e7f2; }
    .hint { margin: 8px 0 0; font-size: .84rem; }
    .notice { min-height: 24px; margin: 14px 0 0; color: #2453c6; overflow-wrap: anywhere; }
    .trace { display: grid; gap: 10px; }
    .trace-item { padding: 13px; border: 1px solid #e5eaf2; border-radius: 11px; background: #fbfcfe; }
    .trace-item strong { display: block; margin-bottom: 5px; font-size: .92rem; }
    .trace-item p { margin: 0; font-size: .88rem; line-height: 1.45; }
    .trace-item pre { margin: 9px 0 0; white-space: pre-wrap; overflow-wrap: anywhere; color: #53617a; font-size: .78rem; }
    .table-wrap { margin-top: 18px; overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; font-size: .88rem; }
    th, td { padding: 10px 8px; border-bottom: 1px solid #e8ecf2; text-align: left; white-space: nowrap; }
    th { color: #61708a; font-weight: 650; }
    .empty { color: #77839a; font-size: .9rem; }
    @media (max-width: 740px) { main { padding: 23px 14px 40px; } .cards { gap: 9px; } .card { padding: 13px 11px; } .card-label { font-size: .78rem; } .layout { grid-template-columns: 1fr; } .panel { padding: 18px; } }
    @media (max-width: 390px) { .cards { grid-template-columns: 1fr; } .card-value { margin-top: 3px; } }
  </style>
</head>
<body>
  <main>
    <header>
      <h1>Personal Income &amp; Expense Tracker</h1>
      <p class="subtitle">Log transactions in plain language, scan a receipt, and keep an eye on your week.</p>
    </header>
    <section class="cards" aria-label="Weekly totals">
      <div class="card"><span class="card-label">Weekly Income</span><strong class="card-value" id="income">₹0.00</strong></div>
      <div class="card"><span class="card-label">Weekly Expenses</span><strong class="card-value" id="expenses">₹0.00</strong></div>
      <div class="card"><span class="card-label">Net Balance</span><strong class="card-value" id="balance">₹0.00</strong></div>
    </section>
    <div class="layout">
      <section class="panel">
        <h2>Send a message or receipt</h2>
        <form id="process-form">
          <label for="message">Natural-language entry</label>
          <input id="message" name="message" type="text" placeholder="Received ₹5,000 pocket money from Parents" autocomplete="off">
          <label for="mode">Agent mode</label>
          <select id="mode" name="mode">
            <option value="demo">Demo (no API key)</option>
            <option value="gemini">Gemini</option>
          </select>
          <p class="hint">Gemini mode uses the server's GEMINI_API_KEY setting.</p>
          <label for="receipt">Receipt image (optional)</label>
          <input id="receipt" name="receipt_image" type="file" accept="image/png,image/jpeg">
          <div class="button-row">
            <button id="submit-button" type="submit">Send to Agent</button>
            <button class="secondary quick-report" type="button">Weekly report</button>
          </div>
        </form>
        <p class="notice" id="notice" role="status" aria-live="polite"></p>
        <div class="button-row">
          <button class="secondary" id="seed-button" type="button">Load demo week</button>
          <button class="secondary" id="reset-button" type="button">Reset transactions</button>
        </div>
      </section>
      <section class="panel">
        <h2>Live Agent Trace</h2>
        <div class="trace" id="trace" aria-live="polite"><p class="empty">Send a message or receipt to see the agent's steps here.</p></div>
      </section>
    </div>
    <section class="panel table-wrap">
      <h2>Recent transactions</h2>
      <div id="transaction-list"><p class="empty">Loading transactions…</p></div>
    </section>
  </main>
  <script>
    const money = value => new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(value || 0);
    const notice = document.getElementById("notice");
    const trace = document.getElementById("trace");

    async function request(url, options) {
      const response = await fetch(url, options);
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "The request could not be completed.");
      return data;
    }

    function renderTrace(result) {
      trace.replaceChildren();
      const reply = document.createElement("p");
      reply.className = result.success ? "empty" : "notice";
      reply.textContent = result.reply || result.error || "No response.";
      trace.append(reply);
      for (const step of result.trace || []) {
        const item = document.createElement("div");
        item.className = "trace-item";
        const title = document.createElement("strong");
        title.textContent = `Step ${step.step_number}: ${step.phase}`;
        const detail = document.createElement("p");
        detail.textContent = step.detail;
        item.append(title, detail);
        if (step.data && Object.keys(step.data).length) {
          const data = document.createElement("pre");
          data.textContent = JSON.stringify(step.data, null, 2);
          item.append(data);
        }
        trace.append(item);
      }
    }

    function inCurrentWeek(value) {
      const date = new Date(`${value}T00:00:00`);
      const today = new Date();
      const mondayOffset = (today.getDay() + 6) % 7;
      const monday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - mondayOffset);
      const nextMonday = new Date(monday.getFullYear(), monday.getMonth(), monday.getDate() + 7);
      return date >= monday && date < nextMonday;
    }

    function renderTransactions(rows) {
      const container = document.getElementById("transaction-list");
      if (!rows.length) {
        container.innerHTML = '<p class="empty">No transactions recorded yet.</p>';
        return;
      }
      const table = document.createElement("table");
      const head = document.createElement("thead");
      head.innerHTML = "<tr><th>Date</th><th>Type</th><th>Category</th><th>Details</th><th>Amount</th></tr>";
      const body = document.createElement("tbody");
      for (const row of rows.slice(0, 12)) {
        const tr = document.createElement("tr");
        for (const value of [row.date, row.entry_type, row.category, row.vendor || row.description, money(Number(row.amount))]) {
          const cell = document.createElement("td");
          cell.textContent = value == null ? "" : String(value);
          tr.append(cell);
        }
        body.append(tr);
      }
      table.append(head, body);
      container.replaceChildren(table);
    }

    async function refreshTransactions() {
      const rows = await request("/api/transactions");
      const week = rows.filter(row => inCurrentWeek(row.date));
      const income = week.filter(row => row.entry_type === "income").reduce((sum, row) => sum + Number(row.amount || 0), 0);
      const expenses = week.filter(row => row.entry_type === "expense").reduce((sum, row) => sum + Number(row.amount || 0), 0);
      document.getElementById("income").textContent = money(income);
      document.getElementById("expenses").textContent = money(expenses);
      document.getElementById("balance").textContent = money(income - expenses);
      renderTransactions(rows);
    }

    document.getElementById("process-form").addEventListener("submit", async event => {
      event.preventDefault();
      const button = document.getElementById("submit-button");
      const body = new FormData();
      body.append("message", document.getElementById("message").value);
      body.append("mode", document.getElementById("mode").value);
      const image = document.getElementById("receipt").files[0];
      if (image) body.append("receipt_image", image);
      button.disabled = true;
      notice.textContent = "The agent is working…";
      try {
        const result = await request("/api/process", { method: "POST", body });
        renderTrace(result);
        notice.textContent = result.reply || result.error || "";
        if (result.success) {
          document.getElementById("message").value = "";
          document.getElementById("receipt").value = "";
        }
        await refreshTransactions();
      } catch (error) {
        notice.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    });

    document.querySelector(".quick-report").addEventListener("click", () => {
      document.getElementById("message").value = "Give me my weekly report";
      document.getElementById("process-form").requestSubmit();
    });

    document.getElementById("seed-button").addEventListener("click", async () => {
      try {
        const result = await request("/api/seed", { method: "POST" });
        notice.textContent = result.message;
        await refreshTransactions();
      } catch (error) { notice.textContent = error.message; }
    });

    document.getElementById("reset-button").addEventListener("click", async () => {
      if (!window.confirm("Reset all transactions? This cannot be undone.")) return;
      try {
        const result = await request("/api/reset", { method: "POST" });
        notice.textContent = result.message;
        trace.innerHTML = '<p class="empty">Send a message or receipt to see the agent\\'s steps here.</p>';
        await refreshTransactions();
      } catch (error) { notice.textContent = error.message; }
    });

    refreshTransactions().catch(error => { notice.textContent = error.message; });
  </script>
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
async def home() -> HTMLResponse:
    return HTMLResponse(HTML_PAGE)


@app.post("/api/process")
async def process_transaction(
    message: str = Form(""),
    mode: Literal["demo", "gemini"] = Form("demo"),
    receipt_image: UploadFile | None = File(None),
) -> dict[str, object]:
    text = message.strip()
    image_input = None
    if receipt_image is not None and receipt_image.filename:
        if receipt_image.content_type and not receipt_image.content_type.startswith("image/"):
            raise HTTPException(status_code=415, detail="Upload a PNG or JPEG receipt image.")
        image_bytes = await receipt_image.read(MAX_RECEIPT_BYTES + 1)
        if len(image_bytes) > MAX_RECEIPT_BYTES:
            raise HTTPException(status_code=413, detail="Receipt images must be 8 MB or smaller.")
        image_input = BytesIO(image_bytes)
        image_input.name = receipt_image.filename
    if not text and image_input is None:
        raise HTTPException(status_code=422, detail="Enter a message or upload a receipt image.")

    agent = ExpenseTrackerAgent(csv_path=CSV_PATH, provider=mode)
    result = agent.process(text or "Please read and log this receipt.", receipt_image=image_input)
    return result.model_dump(mode="json")


@app.post("/api/seed")
async def seed_transactions() -> dict[str, object]:
    reset_expenses(CSV_PATH)
    seeded = seed_demo_expenses(CSV_PATH)
    return {"ok": True, "message": "Demo week loaded.", "transactions": seeded}


@app.post("/api/reset")
async def reset_transactions() -> dict[str, object]:
    reset_expenses(CSV_PATH)
    return {"ok": True, "message": "Transactions reset."}


@app.get("/api/transactions")
async def transactions() -> list[dict[str, object]]:
    frame = load_expenses(CSV_PATH)
    frame = frame.sort_values("date", ascending=False, kind="stable", na_position="last")
    records: list[dict[str, object]] = []
    for row in frame.to_dict(orient="records"):
        record: dict[str, object] = {}
        for key, value in row.items():
            if pd.isna(value):
                record[key] = None
            elif key == "amount":
                record[key] = float(value)
            else:
                record[key] = str(value)
        records.append(record)
    return records
