"""Concurrent duplicate transfer actions: exactly one wins, the others get 409 and stock moves once."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db import session as dbs
from app.db.models import StockLedger, TransferProposal
from app.tests.api_contract_rbac.conftest import API, SeedIds, headers


def test_parallel_dispatches_move_stock_once(
    app_client: TestClient, tokens: dict[str, str], seed_ids: SeedIds, fresh_db: Path
) -> None:
    pid = seed_ids.p_x_ba
    approved = app_client.post(f"{API}/proposals/{pid}/approve", headers=headers(tokens, "officer"))
    assert approved.status_code == 200, approved.text
    workers = 4
    barrier = threading.Barrier(workers)

    def dispatch(_: int) -> int:
        barrier.wait()
        return app_client.post(f"{API}/transfers/{pid}/dispatch", headers=headers(tokens, "admin")).status_code

    with ThreadPoolExecutor(max_workers=workers) as pool:
        codes = sorted(pool.map(dispatch, range(workers)))
    assert codes == [200, 409, 409, 409], codes
    with dbs.session_scope() as s:
        qty = s.scalars(select(TransferProposal.qty).where(TransferProposal.id == pid)).one()
        moved = s.scalar(
            select(func.coalesce(func.sum(StockLedger.qty), 0)).where(
                StockLedger.txn_type == "TRANSFER_OUT", StockLedger.ref_id == pid
            )
        )
    assert moved == -qty  # one dispatch's worth of stock left the donor
