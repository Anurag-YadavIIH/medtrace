"""End-to-end through HTTP: the JSON API and the HTML pages."""

from fastapi.testclient import TestClient

from tests.conftest import PIN, tamper

STOCK = {
    "new_medicine": {
        "brand_name": "Sensodyne",
        "generic_name": "Potassium nitrate",
        "strength": "30 ml",
        "form": "Solution",
        "manufacturer": "Example Ltd",
    },
    "batch_no": "5JAA",
    "mfg_date": "2026-01-01",
    "expiry_date": "2027-12-31",
    "mrp": "115.50",
    "units_per_pack": 1,
    "pack_count": 2,
}


def _create(client: TestClient) -> dict:  # type: ignore[type-arg]
    resp = client.post("/api/v1/stock-entries", json=STOCK)
    assert resp.status_code == 201, resp.text
    return resp.json()  # type: ignore[no-any-return]


# ---------- JSON API ----------


def test_health(client: TestClient) -> None:
    assert client.get("/health").json()["status"] == "ok"


def test_api_flow_create_scan_receive_dispense_recall(client: TestClient) -> None:
    created = _create(client)
    pack = created["packs"][0]
    assert pack["qr_url"].startswith("https://medtrace.test/p/")
    assert created["batch"]["mrp_rupees"] == "115.50"

    scanned = client.post("/api/v1/scans", json={"raw": pack["qr_url"]}).json()
    assert scanned["uid"] == pack["uid"]
    assert scanned["decoded"] == {
        "batch_no": "5JAA",
        "mfg": "2601",
        "exp": "2712",
        "mrp_paise": 11550,
        "units": 1,
    }

    uid = pack["uid"]
    assert client.post(f"/api/v1/packs/{uid}/receive", json={}).json()["status"] == "received"
    dispensed = client.post(f"/api/v1/packs/{uid}/dispense", json={"patient_ref": "opd-9"})
    assert dispensed.json()["status"] == "dispensed"

    recall = client.post(
        "/api/v1/recalls",
        json={"batch_id": created["batch"]["id"], "reason": "NSQ", "source": "CDSCO Oct 2026"},
    )
    assert recall.status_code == 201
    body = recall.json()
    assert [d["patient_ref"] for d in body["dispensed"]] == ["OPD-9"]
    assert len(body["quarantined"]) == 1
    again = client.get(f"/api/v1/recalls/{body['recall_id']}/impact")
    assert again.json() == body


def test_api_errors_have_one_shape(client: TestClient) -> None:
    missing = client.get("/api/v1/packs/0000000000")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"

    uid = _create(client)["packs"][0]["uid"]
    early = client.post(f"/api/v1/packs/{uid}/dispense", json={"patient_ref": "OPD-1"})
    assert early.status_code == 409
    assert early.json()["error"]["code"] == "invalid_transition"

    fake = client.post("/api/v1/scans", json={"raw": "https://medtrace.test/p/0000000000?s=X"})
    assert fake.status_code == 404  # unknown pack is checked before the signature


def test_api_tampered_sticker_is_422(client: TestClient) -> None:
    url = tamper(_create(client)["packs"][0]["qr_url"], batch_no="5JBB")
    resp = client.post("/api/v1/scans", json={"raw": url})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "invalid_signature"


def test_api_lists_medicines(client: TestClient) -> None:
    names = [m["brand_name"] for m in client.get("/api/v1/medicines").json()]
    assert "Paracetamol" in names


# ---------- HTML pages ----------


FORM = {
    "medicine_id": "1",
    "batch_no": "pcm-01",
    "mfg_date": "2026-01-01",
    "expiry_date": "2027-06-30",
    "mrp": "25.00",
    "units_per_pack": "10",
    "pack_count": "3",
    "actor": "clinic",
}


def test_web_stock_entry_review_print(client: TestClient) -> None:
    assert client.get("/stock/new").status_code == 200

    review = client.post("/stock/review", data=FORM)
    assert review.status_code == 200
    assert "Check before printing" in review.text and "PCM-01" in review.text

    done = client.post("/stock", data=FORM, follow_redirects=True)
    assert done.status_code == 200
    assert done.text.count('class="label"') == 3
    assert "<svg" in done.text

    assert "PCM-01" in client.get("/").text


def test_web_review_shows_validation_errors(client: TestClient) -> None:
    bad = {**FORM, "expiry_date": "2025-01-01"}
    resp = client.post("/stock/review", data=bad)
    assert resp.status_code == 422
    assert "Expiry date must be after" in resp.text


def test_web_scan_receive_dispense_and_patient_page(client: TestClient) -> None:
    pack = _create(client)["packs"][0]
    uid, url = pack["uid"], pack["qr_url"]

    assert client.get("/scan").status_code == 200
    page = client.get("/scan/resolve", params={"raw": url})
    assert "Receive into pharmacy stock" in page.text

    client.post(f"/packs/{uid}/receive", data={"actor": "pharmacist"})
    page = client.post(
        f"/packs/{uid}/dispense", data={"patient_ref": "OPD-5"}, follow_redirects=True
    )
    assert "OPD-5" in page.text and "dispensed" in page.text

    # Signed-in pharmacist scanning with the phone camera gets the pharmacist screen.
    staff_view = client.get(url.replace("https://medtrace.test", ""))
    assert "Signature verified" in staff_view.text and "Decoded from the sticker" in staff_view.text

    client.post("/logout")
    patient = client.get(url.replace("https://medtrace.test", ""))
    assert patient.status_code == 200
    assert "Sensodyne" in patient.text
    assert "OPD-5" not in patient.text  # never leak patient data
    assert "could not verify" not in patient.text
    assert "Already dispensed" not in patient.text


def test_web_patient_page_flags_unverified_sticker(client: TestClient) -> None:
    url = tamper(_create(client)["packs"][0]["qr_url"], exp="9912")
    client.post("/logout")
    page = client.get(url.replace("https://medtrace.test", ""))
    assert "could not verify" in page.text


def test_web_recall_flow_and_patient_warning(client: TestClient) -> None:
    created = _create(client)
    batch_id = created["batch"]["id"]
    assert client.get("/recalls").status_code == 200

    detail = client.post(
        "/recalls",
        data={"batch_id": batch_id, "reason": "Assay failure", "source": "CDSCO NSQ Oct 2026"},
        follow_redirects=True,
    )
    assert "packs pulled from stock" in detail.text

    assert "CDSCO NSQ Oct 2026" in client.get("/recalls").text
    url = created["packs"][0]["qr_url"].replace("https://medtrace.test", "")
    client.post("/logout")
    assert "Do not use this medicine" in client.get(url).text


def test_web_reprint_and_html_error_page(client: TestClient) -> None:
    uid = _create(client)["packs"][0]["uid"]
    reprint = client.post(f"/packs/{uid}/reprint", data={"actor": "clinic"})
    assert reprint.text.count('class="label"') == 1

    err = client.post(f"/packs/{uid}/dispense", data={"patient_ref": "OPD-1"})
    assert err.status_code == 409
    assert "That didn't work" in err.text
    assert client.get(f"/packs/{uid}").status_code == 200


# ---------- Sign in and access ----------


def test_staff_pages_and_api_need_sign_in(anon: TestClient) -> None:
    page = anon.get("/stock/new", follow_redirects=False)
    assert page.status_code == 303 and page.headers["location"] == "/login?next=%2Fstock%2Fnew"
    api = anon.get("/api/v1/medicines")
    assert api.status_code == 401 and api.json()["error"]["code"] == "login_required"
    assert anon.get("/api/v1/medicines", headers={"X-Staff-Pin": PIN}).status_code == 200
    assert anon.get("/health").status_code == 200


def test_login_rejects_wrong_pin_and_unsafe_redirects(anon: TestClient) -> None:
    bad = anon.post("/login", data={"pin": "0000"})
    assert bad.status_code == 401 and "Wrong PIN" in bad.text
    ok = anon.post("/login", data={"pin": PIN, "next": "//evil.example"}, follow_redirects=False)
    assert ok.headers["location"] == "/"
    assert anon.get("/login?next=/scan").status_code == 200
    back = anon.post("/login", data={"pin": PIN, "next": "/scan"}, follow_redirects=False)
    assert back.headers["location"] == "/scan"
    anon.post("/logout")
    assert anon.get("/", follow_redirects=False).status_code == 303


def test_demo_stock_is_ready_with_fixed_ids(client: TestClient) -> None:
    assert "PCM-DEMO-01" in client.get("/").text
    pack = client.get("/api/v1/packs/DEM0000001").json()
    assert pack["batch"]["batch_no"] == "PCM-DEMO-01"
    assert pack["qr_url"].startswith("https://medtrace.test/p/DEM0000001?d=")


# ---------- Medicine information ----------


def test_fill_from_official_label_then_review_and_publish(client: TestClient) -> None:
    assert "not reviewed" in client.get("/medicines").text
    filled = client.post("/medicines/1/lookup")
    assert filled.status_code == 200
    assert "minor aches and pains" in filled.text and "dailymed.nlm.nih.gov" in filled.text

    saved = client.post(
        "/medicines/1",
        data={
            "uses": "Relieves minor aches and pains and reduces fever.",
            "dosage": "Do not take more than directed.",
            "side_effects": "Stop use and ask a doctor if pain gets worse.",
            "warnings": "Liver warning: contains paracetamol.",
            "info_source": "U.S. FDA drug label (openFDA), reviewed by clinic pharmacist",
            "info_source_url": "https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid=abc-123",
            "reviewed_by": "R. Sharma",
        },
        follow_redirects=True,
    )
    assert "R. Sharma" in saved.text

    client.post("/logout")
    patient = client.get("/p/DEM0000001").text
    assert "Liver warning" in patient and "Checked by R. Sharma" in patient
    assert "View the official label" in patient


def test_label_lookup_reports_unknown_medicine(client: TestClient) -> None:
    resp = client.post("/medicines/2/lookup")  # amoxicillin is not in the fake label set
    assert resp.status_code == 502 and "No official label found" in resp.text
    assert client.get("/medicines/2").status_code == 200


def test_saving_info_rejects_non_https_links(client: TestClient) -> None:
    resp = client.post(
        "/medicines/1",
        data={
            "info_source": "Insert",
            "info_source_url": "javascript:alert(1)",
            "reviewed_by": "RS",
        },
    )
    assert resp.status_code == 422


# ---------- Hosting: laptop, Render, Vercel ----------


def test_host_variables_are_picked_up(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from medtrace.config import Settings

    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("VERCEL_PROJECT_PRODUCTION_URL", "medtrace-demo.vercel.app")
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@db.example/neondb?sslmode=require")
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.public_base_url == "https://medtrace-demo.vercel.app"
    assert s.database_url == "postgresql+psycopg://u:p@db.example/neondb?sslmode=require"
    assert s.public_deployment and s.uses_https

    monkeypatch.delenv("DATABASE_URL")
    assert Settings(_env_file=None).database_url == "sqlite:////tmp/medtrace.db"  # type: ignore[call-arg]
    monkeypatch.delenv("VERCEL")
    assert Settings(_env_file=None).database_url == "sqlite:///./medtrace.db"  # type: ignore[call-arg]


def test_public_host_with_default_secrets_shows_setup_page(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from medtrace.config import Settings
    from medtrace.main import create_app

    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'x.db'}", public_deployment=True, _env_file=None
    )  # type: ignore[call-arg]
    with TestClient(create_app(settings)) as c:
        page = c.get("/p/DEM0000001")
        assert page.status_code == 503
        assert "MEDTRACE_SIGNING_KEY" in page.text and "MEDTRACE_STAFF_PIN" in page.text
    assert not (tmp_path / "x.db").exists()  # nothing touched before setup


def test_lan_ip_is_an_address() -> None:
    from medtrace.__main__ import lan_ip

    assert lan_ip().count(".") == 3
