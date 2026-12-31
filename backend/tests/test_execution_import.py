import base64
import csv
import io
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from app.api.routes import executions
from app.core.auth import AuthenticatedUser, get_current_user
from app.database.models import ManualExecutionRecord
from app.main import app
from app.options import executions as service
from app.options.executions import CSV_FIELDS, ExecutionImport, preview_csv, preview_xlsx, save_import
from test_manual_executions import SQLiteUTCDateTime, execution


def csv_data(rows: list[dict[str, object]], header: tuple[str, ...] = CSV_FIELDS) -> str:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=header, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def fields(**changes) -> dict[str, object]:
    return execution(**changes).model_dump(mode="json", exclude={"confirmed_executed"})


def xlsx_data(rows: list[dict[str, object]], *, extra_sheet: bool = False) -> str:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(list(CSV_FIELDS))
    for row in rows:
        sheet.append([row[field] for field in CSV_FIELDS])
    if extra_sheet:
        workbook.create_sheet("extra")
    output = io.BytesIO()
    workbook.save(output)
    workbook.close()
    return base64.b64encode(output.getvalue()).decode("ascii")


def test_xlsx_preview_accepts_text_and_numeric_decimal_cells() -> None:
    values = fields(premium="0.123456789012345678")
    values["quantity"] = 2
    result = preview_xlsx(xlsx_data([values]))
    assert str(result.rows[0].premium) == "0.123456789012345678"
    assert str(result.rows[0].quantity) == "2"
    assert result.rows[0].instrument == values["instrument"]


def test_xlsx_preview_rejects_formulas_bad_times_and_oversized_tables() -> None:
    with pytest.raises(ValueError, match="formulas"):
        preview_xlsx(xlsx_data([{**fields(), "premium": "=1+1"}]))
    with pytest.raises(ValueError, match="must be text"):
        preview_xlsx(xlsx_data([{**fields(), "executed_at": datetime(2026, 1, 1)}]))
    with pytest.raises(ValueError, match="exactly one"):
        preview_xlsx(xlsx_data([fields()], extra_sheet=True))
    with pytest.raises(ValueError, match="outside the allowed table"):
        preview_xlsx(xlsx_data([fields()] * 101))
    with pytest.raises(ValueError, match="invalid or unsupported"):
        preview_xlsx(base64.b64encode(b"not an xlsx").decode("ascii"))
    with pytest.raises(ValueError, match="encoding"):
        preview_xlsx("!invalid!")
    data = io.BytesIO(base64.b64decode(xlsx_data([fields()])))
    with ZipFile(data, "a", compression=ZIP_DEFLATED) as archive:
        archive.writestr("oversized.txt", "a" * 2_000_001)
    with pytest.raises(ValueError, match="archive exceeds limits"):
        preview_xlsx(base64.b64encode(data.getvalue()).decode("ascii"))


def test_preview_preserves_precise_values_and_rejects_bad_rows() -> None:
    data = fields(premium="0.123456789012345678", instrument="option, one")
    preview = preview_csv("\ufeff" + csv_data([data]))
    assert str(preview.rows[0].premium) == "0.123456789012345678"
    assert preview.rows[0].instrument == "option, one"
    with pytest.raises(ValueError, match="headers"):
        preview_csv("exchange,instrument\nX,Y\n")
    with pytest.raises(ValueError, match="invalid fields: quantity"):
        preview_csv(csv_data([{**fields(), "quantity": "0"}]))
    with pytest.raises(ValueError, match="invalid fields: record"):
        preview_csv(csv_data([{**fields(), "executed_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()}]))
    with pytest.raises(ValueError, match="at most"):
        preview_csv(csv_data([data] * 101))
    with pytest.raises(ValueError, match="at least one"):
        preview_csv(csv_data([]))


def test_import_requires_confirmation_and_future_times_are_rejected() -> None:
    row = fields()
    with pytest.raises(ValidationError):
        ExecutionImport(rows=[row], confirmed_executed=False)
    with pytest.raises(ValidationError):
        ExecutionImport(rows=[row], confirmed_executed=1)
    row["executed_at"] = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    with pytest.raises(ValidationError, match="future"):
        ExecutionImport(rows=[row], confirmed_executed=True)


def test_import_is_atomic_and_scoped_to_owner(monkeypatch) -> None:
    for name in ("expiry", "executed_at", "recorded_at"):
        monkeypatch.setattr(ManualExecutionRecord.__table__.c[name], "type", SQLiteUTCDateTime())
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE manual_executions (id CHAR(32) PRIMARY KEY, user_id CHAR(32) NOT NULL, "
            "exchange VARCHAR(60), instrument VARCHAR(80), underlying VARCHAR(30), option_type VARCHAR(4), "
            "side VARCHAR(4), strike NUMERIC(38,18), expiry DATETIME, premium NUMERIC(38,18), "
            "quantity NUMERIC(38,18), multiplier NUMERIC(38,18), fees NUMERIC(38,18), "
            "quote_currency VARCHAR(20), fee_currency VARCHAR(20), executed_at DATETIME, recorded_at DATETIME)"
        ))
    owner = uuid4()
    batch = ExecutionImport(rows=[fields(), fields(instrument="another")], confirmed_executed=True)
    duplicate_id = uuid4()
    with monkeypatch.context() as patch:
        patch.setattr(service, "uuid5", lambda *args: duplicate_id)
        with pytest.raises(IntegrityError):
            save_import(owner, batch, engine)
    with engine.connect() as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM manual_executions")).scalar_one() == 0
    records = save_import(owner, batch, engine)
    with pytest.raises(IntegrityError):
        save_import(owner, batch, engine)
    with engine.connect() as connection:
        stored_owners = connection.execute(text("SELECT user_id FROM manual_executions")).scalars().all()
    assert len(records) == 2
    assert len(stored_owners) == 2
    assert all(value == owner.hex for value in stored_owners)
    engine.dispose()


def test_import_endpoints_require_auth_and_use_authenticated_owner(monkeypatch) -> None:
    owner = uuid4()
    captured = []
    monkeypatch.setattr(executions, "save_import", lambda user_id, data: (
        captured.append((user_id, data)) or []
    ))
    preview = {"csv_text": csv_data([fields()])}
    with TestClient(app) as client:
        assert client.post("/api/v1/manual-executions/import/preview", json=preview).status_code == 401
        assert client.post("/api/v1/manual-executions/import/preview-xlsx", json={
            "xlsx_base64": xlsx_data([fields()]),
        }).status_code == 401
        assert client.post("/api/v1/manual-executions/import", json={
            "rows": [fields()], "confirmed_executed": True,
        }).status_code == 401
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(owner))
        try:
            response = client.post("/api/v1/manual-executions/import/preview", json=preview)
            assert response.status_code == 200
            xlsx_response = client.post("/api/v1/manual-executions/import/preview-xlsx", json={
                "xlsx_base64": xlsx_data([fields()]),
            })
            assert xlsx_response.status_code == 200
            assert len(xlsx_response.json()["rows"]) == 1
            response = client.post("/api/v1/manual-executions/import", json={
                "rows": response.json()["rows"], "confirmed_executed": True,
            })
            assert response.status_code == 201
            assert captured[0][0] == owner
            assert len(captured[0][1].rows) == 1
        finally:
            app.dependency_overrides.pop(get_current_user)


def test_import_conflict_does_not_expose_database_details(monkeypatch) -> None:
    def conflict(*args):
        raise IntegrityError("sensitive statement", {}, Exception())

    monkeypatch.setattr(executions, "save_import", conflict)
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(uuid4()))
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/manual-executions/import", json={
                "rows": [fields()], "confirmed_executed": True,
            })
        assert response.status_code == 409
        assert response.json() == {"detail": "Import conflicts with existing records; nothing was saved."}
    finally:
        app.dependency_overrides.pop(get_current_user)
