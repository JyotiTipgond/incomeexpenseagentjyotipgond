import base64
import json
import mimetypes
import os
import re
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import BinaryIO, Literal

from dotenv import load_dotenv
from PIL import Image
from pydantic import ValidationError

from .models import (
    AgentResult,
    AgentTraceStep,
    BudgetStatus,
    ExpenseRecord,
    WeeklyReport,
    normalize_category,
)
from .storage import DEFAULT_CSV_PATH, CsvPath
from .tools import (
    check_weekly_budget,
    generate_weekly_report,
    log_expense,
)

Provider = Literal["auto", "gemini", "openai", "demo"]
ResolvedProvider = Literal["gemini", "openai", "demo"]
ImageInput = str | Path | bytes | bytearray | Image.Image | BinaryIO

_INCOME_PATTERN = re.compile(
    r"\b(received|got|earned|income|pocket\s+money|salary|stipend|freelance|"
    r"scholarship|refund|tutoring|internship|allowance)\b",
    re.IGNORECASE,
)
_WEEKLY_REPORT_PATTERN = re.compile(
    r"\b(weekly\s+(?:report|summary)|report\s+for\s+(?:the\s+)?week|"
    r"summary\s+of\s+(?:my\s+)?week|summari[sz]e\s+(?:my\s+)?week|"
    r"this\s+week.{0,50}(?:spend|spent|earn|earned|income|expense)|"
    r"how\s+much\s+(?:did\s+)?i\s+(?:spend|spent|earn|earned|receive|"
    r"save).{0,50}(?:this\s+week|weekly))\b",
    re.IGNORECASE,
)


class ProviderRequestError(RuntimeError):
    pass


def _parse_transaction_date(value: object) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise ValueError("The extracted transaction date must be text or a date.")
    normalized = value.strip().lower()
    if normalized == "today":
        return date.today()
    if normalized == "yesterday":
        return date.today() - timedelta(days=1)
    return date.fromisoformat(normalized)


class ExpenseTrackerAgent:
    def __init__(
        self,
        csv_path: CsvPath = DEFAULT_CSV_PATH,
        weekly_limit: float = 2000.0,
        provider: Provider = "auto",
        api_key: str | None = None,
        model: str | None = None,
    ) -> None:
        if provider not in {"auto", "gemini", "openai", "demo"}:
            raise ValueError("provider must be 'auto', 'gemini', 'openai', or 'demo'")
        if weekly_limit <= 0:
            raise ValueError("weekly_limit must be greater than zero")

        load_dotenv()
        gemini_key = os.getenv("GEMINI_API_KEY")
        openai_key = os.getenv("OPENAI_API_KEY")
        if provider == "auto":
            if gemini_key:
                selected_provider: ResolvedProvider = "gemini"
            elif openai_key:
                selected_provider = "openai"
            elif api_key:
                selected_provider = "gemini"
            else:
                selected_provider = "demo"
        else:
            selected_provider = provider

        self.csv_path = csv_path
        self.weekly_limit = weekly_limit
        self.provider = selected_provider
        self.api_key = api_key or (
            gemini_key if selected_provider == "gemini" else openai_key
        )
        if model:
            self.model = model
        elif selected_provider == "gemini":
            self.model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
        elif selected_provider == "openai":
            self.model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        else:
            self.model = None

    def process(
        self,
        user_input: str,
        receipt_image: ImageInput | None = None,
    ) -> AgentResult:
        trace = [
            AgentTraceStep(
                step_number=1,
                phase="Input Analysis",
                detail="Received the user's message and checked whether a receipt image was provided.",
                data={
                    "message": user_input,
                    "has_receipt_image": receipt_image is not None,
                },
            )
        ]
        if self._is_weekly_report_request(user_input):
            return self._process_weekly_report(user_input, trace)
        return self._process_transaction(user_input, receipt_image, trace)

    run = process

    @staticmethod
    def _is_weekly_report_request(user_input: str) -> bool:
        return bool(_WEEKLY_REPORT_PATTERN.search(user_input))

    def _process_weekly_report(
        self,
        user_input: str,
        trace: list[AgentTraceStep],
    ) -> AgentResult:
        trace.append(
            AgentTraceStep(
                step_number=2,
                phase="Intent Routing",
                detail="This request asks for a weekly income and expense report.",
                data={"intent": "weekly_report"},
            )
        )
        try:
            report_data = generate_weekly_report(
                weekly_limit=self.weekly_limit,
                csv_path=self.csv_path,
            )
            report = WeeklyReport.model_validate(report_data)
        except (OSError, ValueError, ValidationError) as exc:
            trace.append(
                AgentTraceStep(
                    step_number=3,
                    phase="Tool Call: generate_weekly_report",
                    detail="The weekly report tool could not complete the request.",
                    data={"error": str(exc)},
                )
            )
            return self._failure("weekly_report", str(exc), trace)

        trace.append(
            AgentTraceStep(
                step_number=3,
                phase="Tool Call: generate_weekly_report",
                detail="Collected this week's totals, category breakdowns, and budget status.",
                data={"weekly_report": report.model_dump(mode="json")},
            )
        )
        try:
            reply = (
                report.summary_text
                if self.provider == "demo"
                else self._polish_report(report.summary_text)
            )
        except ProviderRequestError as exc:
            trace.append(
                AgentTraceStep(
                    step_number=4,
                    phase="Natural Language Report",
                    detail="The report was calculated, but the language model could not polish it.",
                    data={"error": str(exc)},
                )
            )
            return self._failure("weekly_report", str(exc), trace, report=report)

        trace.append(
            AgentTraceStep(
                step_number=4,
                phase="Natural Language Report",
                detail="Prepared a clear summary of the week's finances.",
                data={"reply": reply},
            )
        )
        return AgentResult(
            success=True,
            mode=self.provider,
            intent="weekly_report",
            budget_status=report.budget_status,
            weekly_report=report,
            reply=reply,
            trace=trace,
        )

    def _process_transaction(
        self,
        user_input: str,
        receipt_image: ImageInput | None,
        trace: list[AgentTraceStep],
    ) -> AgentResult:
        if self.provider != "demo" and not self.api_key:
            error = f"No API key is configured for the {self.provider} provider."
            trace.append(
                AgentTraceStep(
                    step_number=2,
                    phase="Information Extraction",
                    detail="Extraction could not start because the API key is missing.",
                    data={"error": error},
                )
            )
            return self._failure("log_transaction", error, trace)

        try:
            extracted = self._extract_transaction(user_input, receipt_image)
            record = ExpenseRecord(
                id="pending",
                date=_parse_transaction_date(extracted["date"]),
                entry_type=extracted["entry_type"],
                amount=extracted["amount"],
                category=normalize_category(
                    extracted["category"], extracted["entry_type"]
                ),
                vendor=extracted["vendor"],
                description=extracted["description"],
                source=(
                    "receipt_image"
                    if receipt_image is not None
                    or extracted.get("source") == "receipt_image"
                    else "text"
                ),
            )
        except (OSError, ValueError, ValidationError, ProviderRequestError) as exc:
            trace.append(
                AgentTraceStep(
                    step_number=2,
                    phase="Information Extraction",
                    detail="Could not extract a valid transaction from the input.",
                    data={"error": str(exc)},
                )
            )
            return self._failure("log_transaction", str(exc), trace)

        trace.append(
            AgentTraceStep(
                step_number=2,
                phase="Information Extraction",
                detail=f"Extracted an {record.entry_type} transaction.",
                data={
                    "amount": record.amount,
                    "category": record.category,
                    "date": record.date.isoformat(),
                    "vendor": record.vendor,
                    "source": record.source,
                },
            )
        )
        try:
            saved_data = log_expense(
                amount=record.amount,
                category=record.category,
                vendor=record.vendor,
                expense_date=record.date,
                description=record.description,
                source=record.source,
                entry_type=record.entry_type,
                csv_path=self.csv_path,
            )
            saved_record = ExpenseRecord.model_validate(saved_data)
        except (OSError, ValueError, ValidationError) as exc:
            trace.append(
                AgentTraceStep(
                    step_number=3,
                    phase="Tool Call: log_transaction",
                    detail="The transaction could not be saved.",
                    data={"error": str(exc)},
                )
            )
            return self._failure("log_transaction", str(exc), trace)

        trace.append(
            AgentTraceStep(
                step_number=3,
                phase="Tool Call: log_transaction",
                detail="Saved the transaction to the CSV file.",
                data={"transaction": saved_record.model_dump(mode="json")},
            )
        )
        try:
            budget_data = check_weekly_budget(
                weekly_limit=self.weekly_limit,
                csv_path=self.csv_path,
            )
            budget = BudgetStatus.model_validate(budget_data)
        except (OSError, ValueError, ValidationError) as exc:
            trace.append(
                AgentTraceStep(
                    step_number=4,
                    phase="Tool Call: check_weekly_budget",
                    detail="The transaction was saved, but its weekly budget status could not be checked.",
                    data={"error": str(exc)},
                )
            )
            return self._failure(
                "log_transaction", str(exc), trace, expense=saved_record
            )

        trace.append(
            AgentTraceStep(
                step_number=4,
                phase="Tool Call: check_weekly_budget",
                detail="Checked this week's expenses against the weekly limit.",
                data={"budget_status": budget.model_dump(mode="json")},
            )
        )
        trace.append(
            AgentTraceStep(
                step_number=5,
                phase="Conditional Logic & Alert",
                detail=budget.message,
                data={
                    "status": budget.status,
                    "weekly_spent": budget.weekly_spent,
                    "weekly_limit": budget.weekly_limit,
                },
            )
        )
        description = "Income" if saved_record.entry_type == "income" else "Expense"
        reply = (
            f"{description} logged: ₹{saved_record.amount:,.2f} for "
            f"{saved_record.category} on {saved_record.date.isoformat()}. "
            f"{budget.message}"
        )
        return AgentResult(
            success=True,
            mode=self.provider,
            intent="log_transaction",
            expense=saved_record,
            budget_status=budget,
            reply=reply,
            trace=trace,
        )

    def _extract_transaction(
        self,
        user_input: str,
        receipt_image: ImageInput | None,
    ) -> dict[str, object]:
        if self.provider == "demo":
            return self._extract_demo(user_input, receipt_image)
        prompt = self._extraction_prompt(user_input)
        if self.provider == "gemini":
            response_text = self._extract_with_gemini(prompt, receipt_image)
        else:
            response_text = self._extract_with_openai(prompt, receipt_image)
        data = json.loads(response_text)
        if not isinstance(data, dict):
            raise ValueError("The model response must be a JSON object.")
        if "entry_type" not in data or "amount" not in data:
            raise ValueError("The model response must include entry_type and amount.")
        if not isinstance(data["entry_type"], str):
            raise ValueError("The extracted entry_type must be text.")
        data["entry_type"] = data["entry_type"].strip().lower()
        data.setdefault("date", date.today().isoformat())
        data.setdefault("vendor", "Unknown")
        data.setdefault("description", user_input)
        data.setdefault("source", "receipt_image" if receipt_image is not None else "text")
        if not data.get("category"):
            data["category"] = data.get("description", user_input)
        if not isinstance(data["category"], str):
            raise ValueError("The extracted category must be text.")
        return data

    def _extract_demo(
        self,
        user_input: str,
        receipt_image: ImageInput | None,
    ) -> dict[str, object]:
        sample_receipt = self._sample_receipt_name(user_input, receipt_image)
        if sample_receipt == "lunch_receipt":
            return {
                "entry_type": "expense",
                "amount": 250,
                "category": "Food",
                "date": date.today().isoformat(),
                "vendor": "Campus cafe",
                "description": "Lunch from sample receipt",
                "source": "receipt_image",
            }
        if sample_receipt == "bookstore_receipt":
            return {
                "entry_type": "expense",
                "amount": 850,
                "category": "Books & Study",
                "date": date.today().isoformat(),
                "vendor": "Bookstore",
                "description": "Books from sample receipt",
                "source": "receipt_image",
            }
        if receipt_image is not None:
            raise ValueError(
                "Demo mode can read the sample lunch_receipt and "
                "bookstore_receipt images, but cannot OCR other receipt photos."
            )

        amount = self._extract_demo_amount(user_input)
        transaction_type = (
            "income" if _INCOME_PATTERN.search(user_input) else "expense"
        )
        date_match = re.search(
            r"\b(today|yesterday|\d{4}-\d{2}-\d{2})\b",
            user_input,
            re.IGNORECASE,
        )
        transaction_date = (
            date_match.group(1).lower() if date_match else date.today().isoformat()
        )
        vendor_match = re.search(
            r"\b(?:at|from)\s+(.+?)(?=\s+\b(?:for|on|today|yesterday)\b|$)",
            user_input,
            re.IGNORECASE,
        )
        vendor = vendor_match.group(1).strip(" .,!") if vendor_match else "Unknown"
        return {
            "entry_type": transaction_type,
            "amount": amount,
            "category": normalize_category(user_input, transaction_type),
            "date": transaction_date,
            "vendor": vendor or "Unknown",
            "description": user_input.strip(),
            "source": "text",
        }

    @staticmethod
    def _extract_demo_amount(user_input: str) -> float:
        amount_pattern = r"([\d,]+(?:\.\d{1,2})?)"
        currency_match = re.search(
            rf"(?:₹|rs\.?|inr)\s*{amount_pattern}|{amount_pattern}\s*(?:₹|rs\.?|inr)",
            user_input,
            re.IGNORECASE,
        )
        if currency_match:
            value = next(group for group in currency_match.groups() if group)
        else:
            text_without_dates = re.sub(
                r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}/\d{2,4}\b",
                " ",
                user_input,
            )
            amount_match = re.search(rf"(?<!\w){amount_pattern}(?!\w)", text_without_dates)
            if not amount_match:
                raise ValueError(
                    "I couldn't find an amount. Please include a value such as ₹250."
                )
            value = amount_match.group(1)
        return float(value.replace(",", ""))

    @staticmethod
    def _sample_receipt_name(
        user_input: str,
        receipt_image: ImageInput | None,
    ) -> str | None:
        candidates = [user_input]
        if isinstance(receipt_image, (str, Path)):
            candidates.append(Path(receipt_image).name)
        elif receipt_image is not None:
            image_name = getattr(receipt_image, "name", "")
            if isinstance(image_name, str):
                candidates.append(image_name)
        combined = " ".join(candidates).lower()
        if "lunch_receipt" in combined:
            return "lunch_receipt"
        if "bookstore_receipt" in combined:
            return "bookstore_receipt"
        return None

    @staticmethod
    def _extraction_prompt(user_input: str) -> str:
        return (
            "Extract one student's income or expense transaction from the "
            "message and optional receipt image. Return only a JSON object with "
            "these keys: entry_type (expense or income), amount (positive "
            "number), category, date (YYYY-MM-DD or today/yesterday), vendor, "
            "description. Use Unknown when the vendor is unavailable. Infer a "
            "category from the description if needed. "
            f"Message: {user_input}"
        )

    def _extract_with_gemini(
        self,
        prompt: str,
        receipt_image: ImageInput | None,
    ) -> str:
        from google import genai
        from google.genai import errors, types

        if not self.api_key:
            raise ValueError("A Gemini API key is required.")
        contents: list[object] = [prompt]
        if receipt_image is not None:
            image_bytes, _ = self._read_image(receipt_image)
            with Image.open(BytesIO(image_bytes)) as image:
                contents.append(image.copy())
        try:
            response = genai.Client(api_key=self.api_key).models.generate_content(
                model=self.model,
                contents=contents,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json"
                ),
            )
        except errors.APIError as exc:
            raise ProviderRequestError(f"Gemini request failed: {exc}") from exc
        if not response.text:
            raise ValueError("Gemini returned an empty response.")
        return response.text

    def _extract_with_openai(
        self,
        prompt: str,
        receipt_image: ImageInput | None,
    ) -> str:
        from openai import APIError, OpenAI

        if not self.api_key:
            raise ValueError("An OpenAI API key is required.")
        content: list[dict[str, object]] = [{"type": "text", "text": prompt}]
        if receipt_image is not None:
            image_bytes, mime_type = self._read_image(receipt_image)
            image_base64 = base64.b64encode(image_bytes).decode("ascii")
            content.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:{mime_type};base64,{image_base64}"
                    },
                }
            )
        try:
            response = OpenAI(api_key=self.api_key).chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": "Extract transaction data. Return only valid JSON.",
                    },
                    {"role": "user", "content": content},
                ],
                response_format={"type": "json_object"},
            )
        except APIError as exc:
            raise ProviderRequestError(f"OpenAI request failed: {exc}") from exc
        response_text = response.choices[0].message.content
        if not response_text:
            raise ValueError("OpenAI returned an empty response.")
        return response_text

    @staticmethod
    def _read_image(image: ImageInput) -> tuple[bytes, str]:
        if isinstance(image, Image.Image):
            buffer = BytesIO()
            image.save(buffer, format="PNG")
            return buffer.getvalue(), "image/png"
        if isinstance(image, (bytes, bytearray)):
            return bytes(image), "image/jpeg"
        if isinstance(image, (str, Path)):
            path = Path(image)
            mime_type = mimetypes.guess_type(path.name)[0] or "image/jpeg"
            return path.read_bytes(), mime_type

        image_bytes: bytes
        getvalue = getattr(image, "getvalue", None)
        if callable(getvalue):
            image_bytes = getvalue()
        else:
            image_bytes = image.read()
        mime_type = getattr(image, "type", None)
        if not isinstance(mime_type, str) or not mime_type.startswith("image/"):
            mime_type = "image/jpeg"
        return image_bytes, mime_type

    def _polish_report(self, summary: str) -> str:
        prompt = (
            "Rewrite this weekly personal-finance summary in clear, friendly "
            "language for a student. Preserve every amount, category, budget "
            "status, and fact exactly. Do not add advice or invent details:\n\n"
            f"{summary}"
        )
        if self.provider == "gemini":
            from google import genai
            from google.genai import errors

            if not self.api_key:
                raise ProviderRequestError("A Gemini API key is required.")
            try:
                response = genai.Client(api_key=self.api_key).models.generate_content(
                    model=self.model,
                    contents=prompt,
                )
            except errors.APIError as exc:
                raise ProviderRequestError(f"Gemini request failed: {exc}") from exc
            if not response.text:
                raise ProviderRequestError("Gemini returned an empty report.")
            return response.text.strip()

        from openai import APIError, OpenAI

        if not self.api_key:
            raise ProviderRequestError("An OpenAI API key is required.")
        try:
            response = OpenAI(api_key=self.api_key).chat.completions.create(
                model=self.model,
                messages=[{"role": "user", "content": prompt}],
            )
        except APIError as exc:
            raise ProviderRequestError(f"OpenAI request failed: {exc}") from exc
        content = response.choices[0].message.content
        if not content:
            raise ProviderRequestError("OpenAI returned an empty report.")
        return content.strip()

    def _failure(
        self,
        intent: Literal["log_transaction", "weekly_report"],
        error: str,
        trace: list[AgentTraceStep],
        expense: ExpenseRecord | None = None,
        report: WeeklyReport | None = None,
    ) -> AgentResult:
        return AgentResult(
            success=False,
            mode=self.provider,
            intent=intent,
            expense=expense,
            weekly_report=report,
            budget_status=report.budget_status if report else None,
            reply=f"I couldn't complete the request: {error}",
            trace=trace,
            error=error,
        )
