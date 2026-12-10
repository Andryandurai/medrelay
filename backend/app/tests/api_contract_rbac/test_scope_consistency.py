"""Facility scope answers the same way on every endpoint: an explicit other facility is 403 for a pharmacist."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.tests.api_contract_rbac.conftest import API, SeedIds, headers


def test_explicit_other_facility_is_403_for_procurement_suggestions(app_client: TestClient, tokens: dict[str, str],
                                                                    seed_ids: SeedIds, fresh_db: Path) -> None:
    a, b = seed_ids.fac["A"], seed_ids.fac["B"]
    h = headers(tokens, "pharmacist_a")
    assert app_client.get(f"{API}/procurement/suggestions", headers=h).status_code == 200
    assert app_client.get(f"{API}/procurement/suggestions", headers=h, params={"facility_id": a}).status_code == 200
    other = app_client.get(f"{API}/procurement/suggestions", headers=h, params={"facility_id": b})
    assert other.status_code == 403
    assert other.json()["detail"] == "You can only view your own facility"
    officer = headers(tokens, "officer")
    assert app_client.get(f"{API}/procurement/suggestions", headers=officer, params={"facility_id": b}).status_code == 200


def test_facility_detail_does_not_reveal_which_ids_exist(app_client: TestClient, tokens: dict[str, str],
                                                         seed_ids: SeedIds, fresh_db: Path) -> None:
    h = headers(tokens, "pharmacist_a")
    assert app_client.get(f"{API}/facilities/{seed_ids.fac['A']}", headers=h).status_code == 200
    assert app_client.get(f"{API}/facilities/{seed_ids.fac['B']}", headers=h).status_code == 403
    assert app_client.get(f"{API}/facilities/999999", headers=h).status_code == 403  # same answer as an existing id
    assert app_client.get(f"{API}/facilities/999999", headers=headers(tokens, "admin")).status_code == 404
