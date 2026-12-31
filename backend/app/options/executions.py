import base64
import binascii
import csv
import io
import json
from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from defusedxml import ElementTree as safe_xml
from defusedxml.common import DefusedXmlException
from openpyxl import load_workbook
from openpyxl.utils.cell import coordinate_to_tuple
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet._read_only import ReadOnlyWorksheet
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.database.models import ManualExecutionRecord
from app.database.research import get_engine
from app.database.supabase_http import SupabaseStorageError, get_supabase_http, rows, use_supabase_http


class ExecutionFields(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True, allow_inf_nan=False)

    exchange: str = Field(min_length=1, max_length=60)
    instrument: str = Field(min_length=1, max_length=80)
    underlying: str = Field(min_length=1, max_length=30)
    option_type: Literal["call", "put"]
    side: Literal["buy", "sell"]
    strike: Decimal = Field(gt=0, max_digits=38, decimal_places=18)
    expiry: datetime
    premium: Decimal = Field(ge=0, max_digits=38, decimal_places=18)
    quantity: Decimal = Field(gt=0, max_digits=38, decimal_places=18)
    multiplier: Decimal = Field(gt=0, max_digits=38, decimal_places=18)
    fees: Decimal = Field(ge=0, max_digits=38, decimal_places=18)
    quote_currency: str = Field(min_length=1, max_length=20)
    fee_currency: str = Field(min_length=1, max_length=20)
    executed_at: datetime

    @field_validator("exchange", "instrument", "underlying", "quote_currency", "fee_currency")
    @classmethod
    def require_nonblank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Value must not be blank.")
        return value

    @field_validator("expiry", "executed_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("A timezone is required.")
        return value.astimezone(timezone.utc)

    @model_validator(mode="after")
    def check_expiry(self) -> "ExecutionFields":
        if self.expiry <= self.executed_at:
            raise ValueError("Expiry must be after execution.")
        return self


class ExecutionCreate(ExecutionFields):
    confirmed_executed: Literal[True]

    @field_validator("confirmed_executed", mode="before")
    @classmethod
    def require_confirmation(cls, value: object) -> object:
        if value is not True:
            raise ValueError("Confirm that the trade has already been executed.")
        return value

    @model_validator(mode="after")
    def check_execution_time(self) -> "ExecutionCreate":
        if self.executed_at > datetime.now(timezone.utc):
            raise ValueError("Execution time cannot be in the future.")
        return self


class ExecutionRead(ExecutionFields):
    id: UUID
    recorded_at: datetime
    source: Literal["manual"] = "manual"


CSV_FIELDS = tuple(ExecutionFields.model_fields)
MAX_IMPORT_ROWS = 100
MAX_XLSX_BYTES = 128_000
MAX_XLSX_UNCOMPRESSED = 2_000_000
HTTP_EXECUTION_SELECT = ",".join(
    f"{field}::text" if field in {"strike", "premium", "quantity", "multiplier", "fees"} else field
    for field in ExecutionRead.model_fields if field != "source"
)


class CSVPreviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    csv_text: str = Field(min_length=1, max_length=128_000)


class XLSXPreviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    xlsx_base64: str = Field(min_length=1, max_length=170_668)


class CSVPreview(BaseModel):
    rows: list[ExecutionFields]


class ExecutionImport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[ExecutionFields] = Field(min_length=1, max_length=MAX_IMPORT_ROWS)
    confirmed_executed: Literal[True]

    @field_validator("confirmed_executed", mode="before")
    @classmethod
    def require_confirmation(cls, value: object) -> object:
        if value is not True:
            raise ValueError("Confirm that all imported trades have already been executed.")
        return value

    @model_validator(mode="after")
    def check_execution_times(self) -> "ExecutionImport":
        if any(row.executed_at > datetime.now(timezone.utc) for row in self.rows):
            raise ValueError("Execution times cannot be in the future.")
        return self


def _validate_import_row(values: dict[str, object], location: str) -> ExecutionFields:
    try:
        data = ExecutionCreate.model_validate({**values, "confirmed_executed": True})
    except ValidationError as error:
        fields = ", ".join(sorted({str(item["loc"][0]) if item["loc"] else "record" for item in error.errors()}))
        raise ValueError(f"{location} has invalid fields: {fields}.") from error
    return ExecutionFields.model_validate(data.model_dump(exclude={"confirmed_executed"}))


def preview_csv(csv_text: str) -> CSVPreview:
    """Validate a bounded canonical CSV without writing any records."""
    try:
        reader = csv.reader(io.StringIO(csv_text.lstrip("\ufeff"), newline=""), strict=True)
        header = next(reader, None)
        if header is None or len(header) != len(CSV_FIELDS) or set(header) != set(CSV_FIELDS):
            raise ValueError("CSV headers must match the documented execution fields exactly.")
        rows: list[ExecutionFields] = []
        for row in reader:
            if len(rows) >= MAX_IMPORT_ROWS:
                raise ValueError(f"CSV may contain at most {MAX_IMPORT_ROWS} records.")
            if len(row) != len(header):
                raise ValueError(f"CSV row {reader.line_num} has the wrong number of fields.")
            rows.append(_validate_import_row(dict(zip(header, row)), f"CSV row {reader.line_num}"))
    except csv.Error as error:
        raise ValueError("CSV is malformed.") from error
    if not rows:
        raise ValueError("CSV must contain at least one execution record.")
    return CSVPreview(rows=rows)


def preview_xlsx(encoded: str) -> CSVPreview:
    """Validate a small, single-sheet XLSX without evaluating formulas or writing records."""
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as error:
        raise ValueError("XLSX encoding is invalid.") from error
    if not raw or len(raw) > MAX_XLSX_BYTES:
        raise ValueError("XLSX must be at most 128 KB.")
    try:
        with ZipFile(io.BytesIO(raw)) as archive:
            files = archive.infolist()
            if (len(files) > 100 or len({item.filename for item in files}) != len(files)
                or sum(item.file_size for item in files) > MAX_XLSX_UNCOMPRESSED
                or any(item.flag_bits & 1 for item in files)):
                raise ValueError("XLSX archive exceeds limits or contains unsupported entries.")
            if any(item.filename.lower().endswith("vbaproject.bin") for item in files):
                raise ValueError("Macro-enabled spreadsheets are not supported.")
            for item in files:
                if item.filename.startswith("xl/worksheets/") and item.filename.endswith(".xml"):
                    with archive.open(item) as sheet:
                        for _, element in safe_xml.iterparse(sheet, events=("end",)):
                            tag = element.tag.rsplit("}", 1)[-1]
                            if tag == "f":
                                raise ValueError("XLSX formulas are not supported.")
                            if tag == "c":
                                row, column = coordinate_to_tuple(element.attrib["r"])
                                if row > MAX_IMPORT_ROWS + 1 or column > len(CSV_FIELDS):
                                    raise ValueError("XLSX contains cells outside the allowed table.")
                            if tag == "row" and int(element.attrib.get("r", "0")) > MAX_IMPORT_ROWS + 1:
                                raise ValueError("XLSX contains rows outside the allowed table.")
                            element.clear()
        workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=False, keep_links=False)
    except (BadZipFile, InvalidFileException, ParseError, DefusedXmlException,
            KeyError, IndexError, TypeError, OSError, EOFError) as error:
        raise ValueError("XLSX is invalid or unsupported.") from error
    try:
        if len(workbook.sheetnames) != 1 or not isinstance(workbook.active, ReadOnlyWorksheet):
            raise ValueError("XLSX must contain exactly one worksheet.")
        sheet = workbook.active
        sheet.reset_dimensions()
        iterator = sheet.iter_rows(max_row=MAX_IMPORT_ROWS + 1, max_col=len(CSV_FIELDS), values_only=True)
        header = next(iterator, None)
        if header is None or any(not isinstance(value, str) for value in header) or set(header) != set(CSV_FIELDS):
            raise ValueError("XLSX headers must match the documented execution fields exactly.")
        decimal_fields = {"strike", "premium", "quantity", "multiplier", "fees"}
        rows: list[ExecutionFields] = []
        for row_number, values in enumerate(iterator, start=2):
            if all(value is None for value in values):
                raise ValueError(f"XLSX row {row_number} is empty.")
            mapped: dict[str, object] = {}
            for name, value in zip(header, values):
                if name in decimal_fields and isinstance(value, (int, float)) and not isinstance(value, bool):
                    value = str(value)
                if not isinstance(value, str):
                    raise ValueError(f"XLSX row {row_number}, {name} must be text"
                                     " (numeric cells are allowed only for decimal fields).")
                mapped[name] = value
            rows.append(_validate_import_row(mapped, f"XLSX row {row_number}"))
        if not rows:
            raise ValueError("XLSX must contain at least one execution record.")
        return CSVPreview(rows=rows)
    except (BadZipFile, ParseError, DefusedXmlException, KeyError, TypeError, OSError, EOFError) as error:
        raise ValueError("XLSX is invalid or unsupported.") from error
    finally:
        workbook.close()


def save_import(user_id: UUID, data: ExecutionImport, engine: Engine | None = None) -> list[ExecutionRead]:
    """Save a confirmed batch atomically; records remain user-reported."""
    now = datetime.now(timezone.utc)
    batch = json.dumps([row.model_dump(mode="json") for row in data.rows], sort_keys=True, separators=(",", ":"))
    batch_namespace = uuid5(NAMESPACE_URL, f"gammahive:execution-import:{user_id}:{batch}")
    if use_supabase_http(engine):
        payload = [{"id": str(uuid5(batch_namespace, str(index))), "user_id": str(user_id),
                    "recorded_at": now.isoformat(), **row.model_dump(mode="json")}
                   for index, row in enumerate(data.rows)]
        result = rows(get_supabase_http().request("POST", "manual_executions", params={"select": HTTP_EXECUTION_SELECT}, payload=payload,
                                                  prefer="return=representation"))
        if len(result) != len(payload):
            raise SupabaseStorageError("Supabase execution import returned an unexpected response.")
        return [_execution_from_http(row) for row in result]
    records = [
        ManualExecutionRecord(id=uuid5(batch_namespace, str(index)), user_id=user_id, recorded_at=now, **row.model_dump())
        for index, row in enumerate(data.rows)
    ]
    with Session(engine or get_engine(), expire_on_commit=False) as session, session.begin():
        session.add_all(records)
    return [ExecutionRead.model_validate(record) for record in records]


def save_execution(user_id: UUID, data: ExecutionCreate, engine: Engine | None = None) -> ExecutionRead:
    now = datetime.now(timezone.utc)
    if use_supabase_http(engine):
        payload = {"id": str(uuid4()), "user_id": str(user_id), "recorded_at": now.isoformat(),
                   **data.model_dump(mode="json", exclude={"confirmed_executed"})}
        result = rows(get_supabase_http().request("POST", "manual_executions", params={"select": HTTP_EXECUTION_SELECT}, payload=payload,
                                                  prefer="return=representation"))
        if len(result) != 1:
            raise SupabaseStorageError("Supabase execution creation returned an unexpected response.")
        return _execution_from_http(result[0])
    record = ManualExecutionRecord(
        id=uuid4(), user_id=user_id, recorded_at=now,
        **data.model_dump(exclude={"confirmed_executed"}),
    )
    with Session(engine or get_engine(), expire_on_commit=False) as session, session.begin():
        session.add(record)
    return ExecutionRead.model_validate(record)


def list_executions(user_id: UUID, engine: Engine | None = None) -> list[ExecutionRead]:
    if use_supabase_http(engine):
        return http_execution_records(user_id, 50)
    with Session(engine or get_engine()) as session:
        records = session.scalars(
            select(ManualExecutionRecord)
            .where(ManualExecutionRecord.user_id == user_id)
            .order_by(ManualExecutionRecord.executed_at.desc())
            .limit(50)
        )
        return [ExecutionRead.model_validate(record) for record in records]


def _execution_from_http(row: dict) -> ExecutionRead:
    return ExecutionRead.model_validate({key: value for key, value in row.items() if key in ExecutionRead.model_fields})


def http_execution_records(user_id: UUID, limit: int) -> list[ExecutionRead]:
    result: list[ExecutionRead] = []
    while len(result) < limit:
        page_size = min(1000, limit - len(result))
        page = rows(get_supabase_http().request("GET", "manual_executions", params={
            "user_id": f"eq.{user_id}", "select": HTTP_EXECUTION_SELECT, "order": "executed_at.desc,id.desc",
            "offset": str(len(result)), "limit": str(page_size),
        }))
        result.extend(_execution_from_http(row) for row in page)
        if not page:
            break
    return result
