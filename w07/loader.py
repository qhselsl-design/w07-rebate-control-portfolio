"""원본 CSV(파이프 구분, UTF-8)와 모의 입력을 읽어 모델 객체로 바꾼다. 원본 파일은 읽기만 한다."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

from .models import (
    SOURCE_ORIGINAL,
    Agency,
    Deposit,
    Event,
    Rebate,
    Receivable,
)

ORIGINAL_DIR_NAME = "04_원본데이터"
FILES = {
    "agency": Path("01_corevia/master/m_agency_cv.csv"),
    "rebate": Path("01_corevia/sales/sales_rebate_payment_cv.csv"),
    "deposit": Path("01_corevia/financials/fin_collection_history_cv.csv"),
    "ar": Path("01_corevia/financials/fin_ar_aging_cv.csv"),
}


@dataclass(frozen=True)
class Dataset:
    agencies: tuple[Agency, ...]
    rebates: tuple[Rebate, ...]
    deposits: tuple[Deposit, ...]
    receivables: tuple[Receivable, ...]


def _read(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="|"))


def _date(value: str) -> Optional[date]:
    return None if value == "NONE" else date.fromisoformat(value)


# 저장소에 함께 넣은 원본 사본 (W07이 쓰는 CSV 4개만, 주최 측 데이터룸과 같은 상대 경로)
BUNDLED_DIR = Path(__file__).resolve().parents[1] / "data" / "original"


def find_original_dir(start: Optional[Path] = None) -> Path:
    """원본 데이터 폴더를 찾는다.

    1) 현재 위치에서 상위 폴더로 올라가며 주최 측 데이터룸 `04_원본데이터` 폴더 (과제 폴더 안에서 실행할 때)
    2) 없으면 저장소 안의 사본 `data/original` (다른 컴퓨터에서 저장소만 받아 실행할 때)
    """
    here = (start or Path(__file__)).resolve()
    for parent in [here, *here.parents]:
        candidate = parent / ORIGINAL_DIR_NAME
        if candidate.is_dir():
            return candidate
    if all((BUNDLED_DIR / f).is_file() for f in FILES.values()):
        return BUNDLED_DIR
    raise FileNotFoundError(f"'{ORIGINAL_DIR_NAME}' 폴더도, 저장소의 data/original도 찾지 못했습니다. "
                            "--data 옵션으로 경로를 지정하세요.")


def _agency_from_row(row: dict, valid_from: date, source: str) -> Agency:
    return Agency(
        agency_id=row["agency_id"],
        name=row["agency_name"],
        representative=row["representative_name"],
        business_reg_no=row["business_reg_no"],
        address=row["address"],
        bank_account=row["bank_account_no"],
        rebate_eligible=row["rebate_eligible"] == "True",
        valid_from=valid_from,
        source=source,
    )


def load_original(data_dir: Optional[Path] = None) -> Dataset:
    data_dir = Path(data_dir) if data_dir else find_original_dir()

    agencies = tuple(
        _agency_from_row(r, date.fromisoformat(r["registered_date"]), SOURCE_ORIGINAL)
        for r in _read(data_dir / FILES["agency"])
    )
    rebates = tuple(
        Rebate(
            rebate_id=r["rebate_id"],
            agency_id=r["agency_id"],
            period_ym=r["period_ym"],
            sales=int(r["sales_performance_krw"]),
            amount=int(r["rebate_amount_krw"]),
            status=r["approval_status"],
            approver=None if r["approver"] == "NONE" else r["approver"],
            payment_date=_date(r["payment_date"]),
        )
        for r in _read(data_dir / FILES["rebate"])
    )
    deposits = tuple(
        Deposit(
            deposit_id=r["deposit_id"],
            agency_id=r["agency_id"],
            deposit_date=date.fromisoformat(r["deposit_date"]),
            amount=int(r["amount_krw"]),
            bank_account=r["bank_account_no"],
            matched_ar_id=r["matched_ar_id"],
        )
        for r in _read(data_dir / FILES["deposit"])
    )
    receivables = tuple(
        Receivable(
            ar_id=r["ar_id"],
            agency_id=r["agency_id"],
            invoice_date=date.fromisoformat(r["invoice_date"]),
            due_date=date.fromisoformat(r["due_date"]),
            amount=int(r["amount_krw"]),
            outstanding=int(r["outstanding_krw"]),
            aging_days=int(r["aging_days"]),
        )
        for r in _read(data_dir / FILES["ar"])
        if r["agency_id"] != "NONE"  # B2B 고객 채권(C-1nn)은 W07 범위 밖
    )
    return Dataset(agencies, rebates, deposits, receivables)


EVENT_COLUMNS = ("event_id", "event_type", "occurred_at", "received_at", "effective_from",
                 "source", "original_ref", "reason")
EVENT_PAYLOAD_SKIP = set(EVENT_COLUMNS)


def _event_from_row(row: dict) -> Event:
    return Event(
        event_id=row["event_id"],
        event_type=row["event_type"],
        occurred_at=date.fromisoformat(row["occurred_at"]),
        received_at=date.fromisoformat(row["received_at"]),
        effective_from=date.fromisoformat(row["effective_from"]),
        source=row["source"],
        original_ref=row["original_ref"],
        reason=row["reason"],
        payload={k: v for k, v in row.items() if k not in EVENT_PAYLOAD_SKIP},
    )


def load_mock_events(path: Path) -> tuple[Event, ...]:
    """모의 입력 파일(설계 v2.0 §4.6 표준 형식)을 사건으로 읽는다.

    공통 열 8개가 없으면 오류를 낸다. 원본과 구분되지 않는 추가 행을 막기 위해서다(A05 §6).
    """
    rows = _read(Path(path))
    if rows:
        missing = [c for c in EVENT_COLUMNS if c not in rows[0]]
        if missing:
            raise ValueError(f"{Path(path).name}: 모의 입력 표준 열이 없습니다: {', '.join(missing)}")
    events = tuple(_event_from_row(r) for r in rows)
    for e in events:
        if not (e.occurred_at <= e.received_at):
            raise ValueError(f"{e.event_id}: 발생일({e.occurred_at})이 접수일({e.received_at})보다 늦습니다")
    return events


def load_mock_agency_versions(path: Path) -> tuple[Agency, ...]:
    """마스터 정정 사건을 대리점의 새 버전으로 바꾼다. 적용일(effective_from)이 버전의 시작일이 된다."""
    versions = []
    for e in load_mock_events(path):
        if e.event_type != "마스터정정":
            continue
        a = _agency_from_row(e.payload, e.effective_from, e.source)
        versions.append(Agency(**{**a.__dict__, "event_id": e.event_id}))
    return tuple(versions)


ORDERS_FILE = Path("01_corevia/sales/sales_orders_cv.csv")
_ORDER_CACHE: dict = {}


def load_order_months(start: Optional[Path] = None) -> dict[tuple[str, str], tuple[int, int]]:
    """대리점·월별 주문 (건수, 금액). **참고 신호 전용**(W05 자료, 판정·결재에 쓰지 않음, D7·X2). 파일이 없으면 빈 dict
    (저장소 사본 data/original에는 주문 파일이 없음 → 다른 컴퓨터에서는 이 신호만 빠짐)."""
    try:
        base = find_original_dir(start)
    except FileNotFoundError:
        return {}
    path = base / ORDERS_FILE
    if path in _ORDER_CACHE:
        return _ORDER_CACHE[path]
    out: dict[tuple[str, str], list[int]] = {}
    if path.is_file():
        for row in _read(path):
            if row["agency_id"] == "NONE":
                continue
            k = (row["agency_id"], row["order_date"][:7])
            v = out.setdefault(k, [0, 0])
            v[0] += 1
            v[1] += int(row["order_amount_krw"])
    _ORDER_CACHE[path] = {k: (a, b) for k, (a, b) in out.items()}
    return _ORDER_CACHE[path]
