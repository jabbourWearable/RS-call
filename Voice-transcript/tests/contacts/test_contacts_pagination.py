"""Integration tests for the paginated Contacts list endpoint (feature 023).

Coverage:
  P01  default page returns up to 50 rows                           TestPagination
  P02  explicit page + page_size honored                            TestPagination
  P03  canonical order is created_at DESC + contact_id ASC          TestPagination
  P04  union of pages = full set (INV-1)                            TestPagination
  P05  q substring matches name / email / phone, case-insensitive   TestSearch
  P06  all=true under cap returns full list, truncated=false        TestAllMode
  P08  cross-org isolation                                          TestTenantIsolation
"""
import uuid
import pytest


# ── Helpers ──────────────────────────────────────────────────────────────────

def _create_contact(client, org, name, phone=None, email=None):
    body = {"name": name}
    if phone:
        body["phone_number"] = phone
    if email:
        body["email"] = email
    resp = client.post("/api/v1/contacts/", json=body, headers=org["headers"])
    assert resp.status_code == 201, f"Contact create failed: {resp.text}"
    return resp.json()


def _seed_contacts(client, org, n, name_prefix="contact"):
    ids = []
    for i in range(n):
        c = _create_contact(client, org, f"{name_prefix}-{uuid.uuid4().hex[:6]}-{i}")
        ids.append(c["contact_id"])
    return ids


# ── P01 + P02 ────────────────────────────────────────────────────────────────

class TestPagination:

    def test_default_page_returns_up_to_50(self, client, org_a):
        _seed_contacts(client, org_a, 8, name_prefix="pag-default")
        resp = client.get("/api/v1/contacts/", headers=org_a["headers"])
        assert resp.status_code == 200
        body = resp.json()
        assert body["page"] == 1
        assert body["truncated"] is False
        assert len(body["items"]) <= 50
        # total >= the 8 we just seeded; could be more if previous tests left rows.
        assert body["total"] >= 8

    def test_explicit_page_and_page_size(self, client, org_a):
        _seed_contacts(client, org_a, 13, name_prefix="pag-explicit")
        resp = client.get(
            "/api/v1/contacts/",
            params={"page": 2, "page_size": 5},
            headers=org_a["headers"],
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["page"] == 2
        assert body["page_size"] == 5
        assert len(body["items"]) == 5

    def test_canonical_order_is_created_at_desc(self, client, org_a):
        # Create three contacts back-to-back with unique names so we can verify order.
        marker = uuid.uuid4().hex[:8]
        ids_in_creation_order = []
        for i in range(3):
            c = _create_contact(client, org_a, f"order-{marker}-{i}")
            ids_in_creation_order.append(c["contact_id"])
        resp = client.get(
            "/api/v1/contacts/",
            params={"q": f"order-{marker}", "all": "true"},
            headers=org_a["headers"],
        )
        assert resp.status_code == 200
        returned = [item["contact_id"] for item in resp.json()["items"]]
        assert returned[0] == ids_in_creation_order[-1]
        assert returned[-1] == ids_in_creation_order[0]

    def test_pagination_is_deterministic_union(self, client, org_a):
        marker = uuid.uuid4().hex[:8]
        for i in range(11):
            _create_contact(client, org_a, f"detm-{marker}-{i}")
        seen = set()
        page = 1
        while True:
            resp = client.get(
                "/api/v1/contacts/",
                params={"q": f"detm-{marker}", "page": page, "page_size": 4},
                headers=org_a["headers"],
            )
            assert resp.status_code == 200
            body = resp.json()
            for item in body["items"]:
                cid = item["contact_id"]
                assert cid not in seen
                seen.add(cid)
            if page >= max(1, -(-body["total"] // 4)):
                break
            page += 1
            if page > 20:
                pytest.fail("Pagination loop did not terminate")
        assert len(seen) == 11


# ── P05 ───────────────────────────────────────────────────────────────────────

class TestSearch:

    def test_q_matches_name_case_insensitive(self, client, org_a):
        marker = uuid.uuid4().hex[:8]
        _create_contact(client, org_a, f"David-{marker}")
        _create_contact(client, org_a, f"Sara-{marker}")
        resp = client.get(
            "/api/v1/contacts/",
            params={"q": f"DAVID-{marker}".upper()},
            headers=org_a["headers"],
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1
        assert body["items"][0]["name"].startswith("David")

    def test_q_matches_email(self, client, org_a):
        marker = uuid.uuid4().hex[:8]
        _create_contact(client, org_a, f"contact-{marker}", email=f"hello-{marker}@acme.com")
        resp = client.get(
            "/api/v1/contacts/",
            params={"q": f"hello-{marker}"},
            headers=org_a["headers"],
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1


# ── P06 ───────────────────────────────────────────────────────────────────────

class TestAllMode:

    def test_all_under_cap_returns_full_list(self, client, org_a):
        marker = uuid.uuid4().hex[:8]
        for i in range(15):
            _create_contact(client, org_a, f"allmode-{marker}-{i}")
        resp = client.get(
            "/api/v1/contacts/",
            params={"q": f"allmode-{marker}", "all": "true"},
            headers=org_a["headers"],
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 15
        assert len(body["items"]) == 15
        assert body["truncated"] is False

    def test_page_size_max_bound_enforced(self, client, org_a):
        resp = client.get(
            "/api/v1/contacts/",
            params={"page_size": 2000},
            headers=org_a["headers"],
        )
        assert resp.status_code == 422


# ── P08 ───────────────────────────────────────────────────────────────────────

class TestTenantIsolation:

    def test_org_a_does_not_see_org_b_contacts(self, client, org_a, org_b):
        marker = uuid.uuid4().hex[:8]
        # Org B creates a contact with a distinctive name.
        _create_contact(client, org_b, f"BSECRET-{marker}")
        # Org A searches for that name.
        resp = client.get(
            "/api/v1/contacts/",
            params={"q": f"BSECRET-{marker}"},
            headers=org_a["headers"],
        )
        assert resp.status_code == 200
        assert resp.json()["total"] == 0
