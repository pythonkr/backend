import http

import pytest
from cms.models import DomainGroup, Page, Section, Sitemap
from core.util.testutil import assert_matches_openapi
from django.db import IntegrityError
from django.urls import reverse
from rest_framework.test import APIClient


@pytest.fixture
def domain_group(superuser):
    obj, _ = DomainGroup.objects.get_or_create(
        name="2025년 PyConKR 홈페이지",
        defaults={
            "domains": ["2025.pycon.kr"],
            "created_by": superuser,
            "updated_by": superuser,
        },
    )
    return obj


# ---- Auth -------------------------------------------------------------------


@pytest.mark.django_db
def test_unauthenticated_request_to_domain_group_is_rejected():
    response = APIClient().get(reverse("v1:admin-domain-group-list"))
    assert response.status_code in (http.HTTPStatus.FORBIDDEN, http.HTTPStatus.UNAUTHORIZED)


# ---- DomainGroup CRUD -------------------------------------------------------


@pytest.mark.django_db
def test_domain_group_list(api_client, domain_group):
    response = api_client.get(reverse("v1:admin-domain-group-list"))
    assert response.status_code == http.HTTPStatus.OK
    rows = response.json()["results"]
    assert any(row["name"] == domain_group.name for row in rows)


@pytest.mark.django_db
def test_domain_group_create(api_client):
    response = api_client.post(
        reverse("v1:admin-domain-group-list"),
        data={"name": "2026년 PyConKR 홈페이지", "domains": ["2026.pycon.kr", "pycon.kr"]},
        format="json",
    )
    assert response.status_code == http.HTTPStatus.CREATED, response.json()
    assert DomainGroup.objects.filter(name="2026년 PyConKR 홈페이지").exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "domains",
    [
        ["pycon.kr:8080"],  # 포트
        ["pycon..kr"],  # 연속 점
        [],  # 빈 배열
    ],
)
def test_domain_group_create_rejects_invalid_domains(api_client, domains):
    response = api_client.post(
        reverse("v1:admin-domain-group-list"),
        data={"name": "bad", "domains": domains},
        format="json",
    )
    assert response.status_code == http.HTTPStatus.BAD_REQUEST


@pytest.mark.django_db
@pytest.mark.parametrize(
    "input_domains,expected",
    [
        (["PYCON.KR"], ["pycon.kr"]),
        ([" pycon.kr "], ["pycon.kr"]),
        (["pycon.kr", "PYCON.KR"], ["pycon.kr"]),
        (["pycon.kr", "pycon.kr"], ["pycon.kr"]),
        (["https://2026.pycon.kr/about?x=1"], ["2026.pycon.kr"]),
        (["http://pycon.kr/"], ["pycon.kr"]),
        (["pycon.kr#top"], ["pycon.kr"]),
    ],
)
def test_domain_group_create_normalizes_domains(api_client, input_domains, expected):
    response = api_client.post(
        reverse("v1:admin-domain-group-list"),
        data={"name": "n", "domains": input_domains},
        format="json",
    )
    assert response.status_code == http.HTTPStatus.CREATED, response.json()
    assert response.json()["domains"] == expected


# ---- DB-level overlap trigger (race-safe) -----------------------------------


@pytest.mark.django_db(transaction=True)
def test_db_trigger_rejects_overlapping_domain_on_insert():
    DomainGroup.objects.create(name="A", domains=["x.pycon.kr"])
    with pytest.raises(IntegrityError):
        DomainGroup.objects.create(name="B", domains=["x.pycon.kr", "y.pycon.kr"])


@pytest.mark.django_db(transaction=True)
def test_db_trigger_rejects_overlapping_domain_on_update():
    DomainGroup.objects.create(name="A", domains=["x.pycon.kr"])
    other = DomainGroup.objects.create(name="B", domains=["y.pycon.kr"])
    with pytest.raises(IntegrityError):
        other.domains = ["x.pycon.kr"]
        other.save()


@pytest.mark.django_db(transaction=True)
def test_db_trigger_ignores_soft_deleted_groups():
    a = DomainGroup.objects.create(name="A", domains=["x.pycon.kr"])
    a.delete()
    DomainGroup.objects.create(name="B", domains=["x.pycon.kr"])  # 같은 도메인 재사용 허용


# ---- DomainGroup constraints ------------------------------------------------


@pytest.mark.django_db
def test_domain_group_create_rejects_overlapping_domain(api_client, domain_group):
    response = api_client.post(
        reverse("v1:admin-domain-group-list"),
        data={"name": "다른 그룹", "domains": ["2025.pycon.kr", "new.pycon.kr"]},
        format="json",
    )
    assert response.status_code == http.HTTPStatus.BAD_REQUEST


@pytest.mark.django_db
def test_domain_group_update_can_keep_own_domains(api_client, domain_group):
    response = api_client.patch(
        reverse("v1:admin-domain-group-detail", kwargs={"pk": domain_group.id}),
        data={"domains": ["2025.pycon.kr", "another.pycon.kr"]},
        format="json",
    )
    assert response.status_code == http.HTTPStatus.OK, response.json()
    domain_group.refresh_from_db()
    assert set(domain_group.domains) == {"2025.pycon.kr", "another.pycon.kr"}


@pytest.mark.django_db
def test_domain_group_create_rejects_duplicate_name(api_client, domain_group):
    response = api_client.post(
        reverse("v1:admin-domain-group-list"),
        data={"name": domain_group.name, "domains": ["new.pycon.kr"]},
        format="json",
    )
    assert response.status_code == http.HTTPStatus.BAD_REQUEST


# ---- DomainGroup auto-creates default Sitemap -------------------------------


@pytest.mark.django_db
def test_creating_domain_group_auto_creates_default_sitemap_page_section(api_client):
    response = api_client.post(
        reverse("v1:admin-domain-group-list"),
        data={"name": "신규 그룹", "domains": ["new.pycon.kr"]},
        format="json",
    )
    assert response.status_code == http.HTTPStatus.CREATED, response.json()

    group = DomainGroup.objects.get(name="신규 그룹")
    sitemaps = list(group.sitemaps.filter_active())
    assert len(sitemaps) == 1
    assert sitemaps[0].name == "신규 그룹"
    assert sitemaps[0].route_code == ""

    page = sitemaps[0].page
    assert page is not None
    assert page.title == "신규 그룹"
    assert Section.objects.filter_active().filter(page=page).count() == 1


@pytest.mark.django_db
def test_updating_empty_group_auto_creates_default_sitemap(api_client, domain_group):
    assert domain_group.sitemaps.filter_active().count() == 0

    response = api_client.patch(
        reverse("v1:admin-domain-group-detail", kwargs={"pk": domain_group.id}),
        data={"name": "수정된 이름"},
        format="json",
    )
    assert response.status_code == http.HTTPStatus.OK, response.json()
    assert domain_group.sitemaps.filter_active().count() == 1


@pytest.mark.django_db
def test_updating_non_empty_group_does_not_create_extra_sitemap(api_client, superuser, domain_group):
    page = Page.objects.create(title="t", subtitle="s", created_by=superuser, updated_by=superuser)
    Sitemap.objects.create(
        name="existing",
        page=page,
        domain_group=domain_group,
        created_by=superuser,
        updated_by=superuser,
    )
    assert domain_group.sitemaps.filter_active().count() == 1

    response = api_client.patch(
        reverse("v1:admin-domain-group-detail", kwargs={"pk": domain_group.id}),
        data={"name": "수정된 이름"},
        format="json",
    )
    assert response.status_code == http.HTTPStatus.OK, response.json()
    assert domain_group.sitemaps.filter_active().count() == 1


# ---- DomainGroup destroy ----------------------------------------------------


@pytest.fixture
def guard_group(superuser):
    # destroy 테스트들이 "마지막 그룹 삭제 불가" 규칙에 걸리지 않도록 별도의 그룹을 시드.
    return DomainGroup.objects.create(
        name="guard", domains=["guard.pycon.kr"], created_by=superuser, updated_by=superuser
    )


@pytest.mark.django_db
def test_destroy_domain_group_with_lone_root_succeeds_leaving_page(api_client, superuser, guard_group):
    # lone root만 함께 삭제. Page/Section은 보존 (dangling이 되더라도 의도적 삭제 회피로 안전성 우선).
    group = DomainGroup.objects.create(name="A", domains=["a.pycon.kr"], created_by=superuser, updated_by=superuser)
    page = Page.objects.create(title="A", subtitle="A", created_by=superuser, updated_by=superuser)
    section = Section.objects.create(page=page, order=0, body="", created_by=superuser, updated_by=superuser)
    sitemap = Sitemap.objects.create(
        name="root", domain_group=group, route_code="", page=page, created_by=superuser, updated_by=superuser
    )

    response = api_client.delete(reverse("v1:admin-domain-group-detail", kwargs={"pk": group.id}))
    assert response.status_code == http.HTTPStatus.NO_CONTENT

    group.refresh_from_db()
    sitemap.refresh_from_db()
    page.refresh_from_db()
    section.refresh_from_db()
    assert group.deleted_at is not None
    assert sitemap.deleted_at is not None
    assert page.deleted_at is None
    assert section.deleted_at is None


@pytest.mark.django_db
def test_destroy_domain_group_with_multiple_sitemaps_rejected(api_client, superuser, guard_group):
    group = DomainGroup.objects.create(name="A", domains=["a.pycon.kr"], created_by=superuser, updated_by=superuser)
    Sitemap.objects.create(name="r1", domain_group=group, route_code="", created_by=superuser, updated_by=superuser)
    Sitemap.objects.create(
        name="r2", domain_group=group, route_code="other", created_by=superuser, updated_by=superuser
    )

    response = api_client.delete(reverse("v1:admin-domain-group-detail", kwargs={"pk": group.id}))
    assert response.status_code == http.HTTPStatus.BAD_REQUEST

    group.refresh_from_db()
    assert group.deleted_at is None


@pytest.mark.django_db
def test_destroy_domain_group_with_sitemap_having_children_rejected(api_client, superuser, guard_group):
    group = DomainGroup.objects.create(name="A", domains=["a.pycon.kr"], created_by=superuser, updated_by=superuser)
    parent = Sitemap.objects.create(
        name="parent", domain_group=group, route_code="", created_by=superuser, updated_by=superuser
    )
    Sitemap.objects.create(
        name="child",
        domain_group=group,
        route_code="child",
        parent_sitemap=parent,
        created_by=superuser,
        updated_by=superuser,
    )

    response = api_client.delete(reverse("v1:admin-domain-group-detail", kwargs={"pk": group.id}))
    assert response.status_code == http.HTTPStatus.BAD_REQUEST

    group.refresh_from_db()
    assert group.deleted_at is None


@pytest.mark.django_db
def test_destroy_last_domain_group_rejected(api_client, domain_group):
    # 유일한 그룹은 삭제 불가
    assert DomainGroup.objects.filter_active().count() == 1
    response = api_client.delete(reverse("v1:admin-domain-group-detail", kwargs={"pk": domain_group.id}))
    assert response.status_code == http.HTTPStatus.BAD_REQUEST
    domain_group.refresh_from_db()
    assert domain_group.deleted_at is None


@pytest.mark.django_db
def test_destroy_sitemap_with_children_rejected_until_children_are_gone(api_client, superuser, domain_group):
    parent = Sitemap.objects.create(
        name="parent", domain_group=domain_group, route_code="p", created_by=superuser, updated_by=superuser
    )
    child = Sitemap.objects.create(
        name="child",
        domain_group=domain_group,
        route_code="c",
        parent_sitemap=parent,
        created_by=superuser,
        updated_by=superuser,
    )
    url = reverse("v1:admin-sitemap-detail", kwargs={"pk": parent.id})

    response = api_client.delete(url)
    assert response.status_code == http.HTTPStatus.BAD_REQUEST
    parent.refresh_from_db()
    assert parent.deleted_at is None

    child.delete()
    assert api_client.delete(url).status_code == http.HTTPStatus.NO_CONTENT


@pytest.mark.django_db
def test_destroy_domain_group_shows_blocked_reason_in_list(api_client, superuser, domain_group, guard_group):
    Sitemap.objects.create(
        name="r1", domain_group=domain_group, route_code="", created_by=superuser, updated_by=superuser
    )
    Sitemap.objects.create(
        name="r2", domain_group=domain_group, route_code="x", created_by=superuser, updated_by=superuser
    )
    Sitemap.objects.create(
        name="root", domain_group=guard_group, route_code="", created_by=superuser, updated_by=superuser
    )

    rows = {r["id"]: r for r in api_client.get(reverse("v1:admin-domain-group-list")).json()["results"]}

    assert rows[str(domain_group.id)]["delete_blocked_reason"]
    assert rows[str(guard_group.id)]["delete_blocked_reason"] is None
    assert (
        api_client.delete(reverse("v1:admin-domain-group-detail", kwargs={"pk": guard_group.id})).status_code
        == http.HTTPStatus.NO_CONTENT
    )


@pytest.mark.django_db
def test_destroy_last_domain_group_shows_blocked_reason(api_client, domain_group):
    [row] = api_client.get(reverse("v1:admin-domain-group-list")).json()["results"]

    assert row["delete_blocked_reason"] == "마지막 도메인 그룹은 삭제할 수 없습니다."


@pytest.mark.django_db
def test_destroy_domain_group_rejected_when_lone_root_has_child_in_another_group(api_client, superuser, guard_group):
    group = DomainGroup.objects.create(name="A", domains=["a.pycon.kr"], created_by=superuser, updated_by=superuser)
    root = Sitemap.objects.create(
        name="root",
        domain_group=group,
        route_code="",
        external_link="https://e.com",
        created_by=superuser,
        updated_by=superuser,
    )
    Sitemap.objects.create(
        name="child",
        domain_group=guard_group,
        route_code="c",
        parent_sitemap=root,
        external_link="https://e.com",
        created_by=superuser,
        updated_by=superuser,
    )

    listed = {row["id"]: row for row in api_client.get(reverse("v1:admin-domain-group-list")).json()["results"]}
    response = api_client.delete(reverse("v1:admin-domain-group-detail", kwargs={"pk": group.id}))

    assert listed[str(group.id)]["delete_blocked_reason"] is not None
    assert response.status_code == http.HTTPStatus.BAD_REQUEST
    root.refresh_from_db()
    assert root.deleted_at is None


# ---- Sitemap admin serializer exposes domain_group --------------------------


@pytest.mark.django_db
def test_sitemap_admin_serializer_exposes_domain_group(api_client, superuser, domain_group):
    page = Page.objects.create(title="t", subtitle="s", created_by=superuser, updated_by=superuser)
    sitemap = Sitemap.objects.create(
        name="x",
        page=page,
        domain_group=domain_group,
        created_by=superuser,
        updated_by=superuser,
    )

    response = api_client.get(reverse("v1:admin-sitemap-list"))
    assert response.status_code == http.HTTPStatus.OK

    rows = response.json()["results"]
    row = next(r for r in rows if r["id"] == str(sitemap.id))
    assert row["domain_group"] == str(domain_group.id)


# ---- Sitemap (domain_group, parent, route_code) unique 사전 검증 ------------


@pytest.fixture
def page(superuser):
    return Page.objects.create(title="t", subtitle="s", created_by=superuser, updated_by=superuser)


@pytest.mark.django_db
def test_sitemap_create_rejects_duplicate_route_code(api_client, superuser, domain_group, page):
    Sitemap.objects.create(
        name="about",
        route_code="about",
        page=page,
        domain_group=domain_group,
        created_by=superuser,
        updated_by=superuser,
    )

    response = api_client.post(
        reverse("v1:admin-sitemap-list"),
        data={"domain_group": str(domain_group.id), "route_code": "about", "name_ko": "소개", "page": str(page.id)},
        format="json",
    )
    assert response.status_code == http.HTTPStatus.BAD_REQUEST, response.json()
    assert any(err["attr"] == "route_code" for err in response.json()["errors"])


@pytest.mark.django_db
def test_sitemap_create_allows_same_route_code_under_different_parent(api_client, superuser, domain_group, page):
    parent = Sitemap.objects.create(
        name="parent",
        route_code="parent",
        page=page,
        domain_group=domain_group,
        created_by=superuser,
        updated_by=superuser,
    )
    # 루트에 동일 route_code가 있어도 다른 parent 하위라면 허용
    Sitemap.objects.create(
        name="dup-root",
        route_code="dup",
        page=page,
        domain_group=domain_group,
        created_by=superuser,
        updated_by=superuser,
    )

    response = api_client.post(
        reverse("v1:admin-sitemap-list"),
        data={
            "domain_group": str(domain_group.id),
            "parent_sitemap": str(parent.id),
            "route_code": "dup",
            "name_ko": "중복아님",
            "page": str(page.id),
        },
        format="json",
    )
    assert response.status_code == http.HTTPStatus.CREATED, response.json()


@pytest.mark.django_db
def test_sitemap_create_allows_same_route_code_in_other_domain_group(api_client, superuser, domain_group, page):
    other = DomainGroup.objects.create(
        name="다른 그룹", domains=["other.pycon.kr"], created_by=superuser, updated_by=superuser
    )
    Sitemap.objects.create(
        name="about",
        route_code="about",
        page=page,
        domain_group=domain_group,
        created_by=superuser,
        updated_by=superuser,
    )

    response = api_client.post(
        reverse("v1:admin-sitemap-list"),
        data={"domain_group": str(other.id), "route_code": "about", "name_ko": "소개", "page": str(page.id)},
        format="json",
    )
    assert response.status_code == http.HTTPStatus.CREATED, response.json()


@pytest.mark.django_db
def test_sitemap_create_allows_route_code_of_soft_deleted(api_client, superuser, domain_group, page):
    existing = Sitemap.objects.create(
        name="about",
        route_code="about",
        page=page,
        domain_group=domain_group,
        created_by=superuser,
        updated_by=superuser,
    )
    existing.delete()  # soft delete → unique 제약 대상에서 제외

    response = api_client.post(
        reverse("v1:admin-sitemap-list"),
        data={"domain_group": str(domain_group.id), "route_code": "about", "name_ko": "소개", "page": str(page.id)},
        format="json",
    )
    assert response.status_code == http.HTTPStatus.CREATED, response.json()


@pytest.mark.django_db
def test_sitemap_update_rejects_duplicate_route_code(api_client, superuser, domain_group, page):
    Sitemap.objects.create(
        name="about",
        route_code="about",
        page=page,
        domain_group=domain_group,
        created_by=superuser,
        updated_by=superuser,
    )
    target = Sitemap.objects.create(
        name="contact",
        route_code="contact",
        page=page,
        domain_group=domain_group,
        created_by=superuser,
        updated_by=superuser,
    )

    response = api_client.patch(
        reverse("v1:admin-sitemap-detail", kwargs={"pk": target.id}),
        data={"route_code": "about"},
        format="json",
    )
    assert response.status_code == http.HTTPStatus.BAD_REQUEST, response.json()


@pytest.mark.django_db
def test_sitemap_update_allows_keeping_own_route_code(api_client, superuser, domain_group, page):
    target = Sitemap.objects.create(
        name="about",
        route_code="about",
        page=page,
        domain_group=domain_group,
        created_by=superuser,
        updated_by=superuser,
    )

    response = api_client.patch(
        reverse("v1:admin-sitemap-detail", kwargs={"pk": target.id}),
        data={"name_ko": "소개 수정"},
        format="json",
    )
    assert response.status_code == http.HTTPStatus.OK, response.json()


@pytest.mark.django_db
def test_sitemap_admin_filter_by_domain_group(api_client, superuser):
    group_a = DomainGroup.objects.create(name="A", domains=["a.pycon.kr"], created_by=superuser, updated_by=superuser)
    group_b = DomainGroup.objects.create(name="B", domains=["b.pycon.kr"], created_by=superuser, updated_by=superuser)
    page = Page.objects.create(title="t", subtitle="s", created_by=superuser, updated_by=superuser)

    sitemap_a = Sitemap.objects.create(
        name="A-sitemap", page=page, domain_group=group_a, created_by=superuser, updated_by=superuser
    )
    Sitemap.objects.create(
        name="B-sitemap", page=page, domain_group=group_b, created_by=superuser, updated_by=superuser
    )

    response = api_client.get(reverse("v1:admin-sitemap-list"), {"domain_group": str(group_a.id)})
    assert response.status_code == http.HTTPStatus.OK
    rows = response.json()["results"]
    assert {r["id"] for r in rows} == {str(sitemap_a.id)}


@pytest.mark.django_db
def test_page_section_endpoints_return_plain_array(api_client, page):
    Section.objects.create(page=page, order=0, body="")

    response = api_client.get(reverse("v1:admin-page-list-sections", kwargs={"pk": page.id}))
    assert response.status_code == http.HTTPStatus.OK
    assert len(response.json()) == 1
    assert_matches_openapi(response, "/v1/admin-api/cms/page/{id}/section/")

    response = api_client.put(
        reverse("v1:admin-page-bulk-update-sections", kwargs={"pk": page.id}),
        data={
            "sections": [{"order": 0, "body_ko": "가", "body_en": "a"}, {"order": 1, "body_ko": "나", "body_en": "b"}]
        },
        format="json",
    )
    assert response.status_code == http.HTTPStatus.OK, response.json()
    assert [row["body_ko"] for row in response.json()] == ["가", "나"]
    assert_matches_openapi(response, "/v1/admin-api/cms/page/{id}/section/bulk-update/")


# ---- 응답 필드 ----------------------------------------------------------------


@pytest.mark.django_db
def test_sitemap_admin_reads_and_writes_display_period(api_client, superuser, domain_group):
    sitemap = Sitemap.objects.create(
        name="m",
        domain_group=domain_group,
        route_code="m",
        external_link="https://example.com",
        created_by=superuser,
        updated_by=superuser,
    )
    url = reverse("v1:admin-sitemap-detail", kwargs={"pk": sitemap.id})

    ok = api_client.patch(url, {"display_start_at": "2026-01-01T00:00:00+09:00"}, format="json")
    inverted = api_client.patch(url, {"display_end_at": "2025-01-01T00:00:00+09:00"}, format="json")

    assert ok.status_code == http.HTTPStatus.OK and ok.json()["display_end_at"] is None
    assert inverted.status_code == http.HTTPStatus.BAD_REQUEST


@pytest.mark.django_db
def test_page_selectables_declare_updated_at(api_client):
    response = api_client.get(reverse("v1:admin-page-response-selectables"))

    assert response.json()["meta_schema"]["updated_at"]["label"] == "수정일"


@pytest.mark.django_db
def test_page_selectables_show_linked_menu_addresses_without_n_plus_one(
    api_client, superuser, domain_group, django_assert_max_num_queries
):
    host = domain_group.domains[0]

    def make_linked_page(title: str) -> Page:
        page = Page.objects.create(title=title, subtitle="s", created_by=superuser, updated_by=superuser)
        parent = Sitemap.objects.create(
            name=f"{title}-p",
            domain_group=domain_group,
            route_code=f"{title}-p",
            external_link="https://e.com",
            created_by=superuser,
            updated_by=superuser,
        )
        Sitemap.objects.create(
            name=title,
            domain_group=domain_group,
            parent_sitemap=parent,
            route_code=title,
            page=page,
            created_by=superuser,
            updated_by=superuser,
        )
        return page

    linked = make_linked_page("coc")
    removed = Sitemap.objects.create(
        name="old", domain_group=domain_group, route_code="old", page=linked, created_by=superuser, updated_by=superuser
    )
    removed.delete()
    Page.objects.create(title="orphan", subtitle="s", created_by=superuser, updated_by=superuser)

    url = reverse("v1:admin-page-response-selectables")
    meta = {row["title"]: row["meta"]["linked_routes"] for row in api_client.get(url).json()["results"]}
    assert meta == {"coc": f"{host}/coc-p/coc", "orphan": ""}

    for i in range(3):
        make_linked_page(f"p{i}")
    with django_assert_max_num_queries(8):
        api_client.get(url)


@pytest.mark.django_db
def test_page_linked_route_under_home_menu_has_single_slash(api_client, superuser, domain_group):
    page = Page.objects.create(title="about", subtitle="s", created_by=superuser, updated_by=superuser)
    home = Sitemap.objects.create(
        name="home",
        domain_group=domain_group,
        route_code="",
        external_link="https://e.com",
        created_by=superuser,
        updated_by=superuser,
    )
    Sitemap.objects.create(
        name="about",
        domain_group=domain_group,
        parent_sitemap=home,
        route_code="about",
        page=page,
        created_by=superuser,
        updated_by=superuser,
    )

    rows = api_client.get(reverse("v1:admin-page-response-selectables")).json()["results"]

    assert {r["title"]: r["meta"]["linked_routes"] for r in rows}["about"] == f"{domain_group.domains[0]}/about"
