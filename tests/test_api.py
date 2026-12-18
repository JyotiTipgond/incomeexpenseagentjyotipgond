from pathlib import Path

from fastapi.testclient import TestClient

from api import index

client = TestClient(index.app)


def test_home_page_returns_mobile_tracker() -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert "Personal Income &amp; Expense Tracker" in response.text
    assert "Live Agent Trace" in response.text


def test_process_and_transaction_endpoints_use_configured_csv(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(index, "CSV_PATH", tmp_path / "transactions.csv")

    response = client.post(
        "/api/process",
        data={"message": "Received ₹5000 pocket money from Parents", "mode": "demo"},
    )
    transactions = client.get("/api/transactions")

    assert response.status_code == 200
    assert response.json()["success"] is True
    assert response.json()["expense"]["entry_type"] == "income"
    assert transactions.status_code == 200
    assert len(transactions.json()) == 1
    assert transactions.json()[0]["amount"] == 5000


def test_process_accepts_receipt_upload(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(index, "CSV_PATH", tmp_path / "transactions.csv")
    receipt = Path(__file__).resolve().parents[1] / "sample_receipts" / "lunch_receipt.png"

    response = client.post(
        "/api/process",
        data={"message": "Read this receipt", "mode": "demo"},
        files={"receipt_image": (receipt.name, receipt.read_bytes(), "image/png")},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["success"] is True
    assert result["expense"]["amount"] == 250
    assert result["expense"]["source"] == "receipt_image"


def test_seed_and_reset_endpoints(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(index, "CSV_PATH", tmp_path / "transactions.csv")

    seeded = client.post("/api/seed")
    reset = client.post("/api/reset")
    transactions = client.get("/api/transactions")

    assert seeded.status_code == 200
    assert len(seeded.json()["transactions"]) == 5
    assert reset.status_code == 200
    assert transactions.json() == []
