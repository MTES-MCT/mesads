import pytest
from django.urls import reverse

from mesads.app.models import ADSManagerRequest
from mesads.users.models import PermissionAuditEntry, UserAuditEntry


@pytest.fixture
def admin_client(user_factory, client_factory):
    admin = user_factory(email="admin@example.com", is_staff=True, is_superuser=True)
    return client_factory(admin)


def get_form_data(user, **overrides):
    data = {
        "email": user.email,
        "is_active": "on",
    }
    data.update(overrides)
    return data


@pytest.mark.django_db
def test_admin_allows_proconnect_link_on_legacy_user(admin_client, user_factory):
    legacy_user = user_factory(email="legacy@example.com", proconnect_sub=None)
    url = reverse("admin:users_user_change", args=[legacy_user.pk])

    response = admin_client.post(
        url, get_form_data(legacy_user, proconnect_link_allowed="on")
    )

    assert response.status_code == 302
    legacy_user.refresh_from_db()
    assert legacy_user.proconnect_link_allowed is True

    entry = PermissionAuditEntry.objects.get(target_user=legacy_user)
    assert entry.action == PermissionAuditEntry.Action.PROCONNECT_LINK_ALLOWED
    assert entry.actor.email == "admin@example.com"
    assert not UserAuditEntry.objects.filter(user=legacy_user).exists()


@pytest.mark.django_db
def test_admin_revokes_proconnect_link(admin_client, user_factory):
    legacy_user = user_factory(proconnect_sub=None, proconnect_link_allowed=True)
    url = reverse("admin:users_user_change", args=[legacy_user.pk])

    response = admin_client.post(url, get_form_data(legacy_user))

    assert response.status_code == 302
    legacy_user.refresh_from_db()
    assert legacy_user.proconnect_link_allowed is False
    entry = PermissionAuditEntry.objects.get(target_user=legacy_user)
    assert entry.action == PermissionAuditEntry.Action.PROCONNECT_LINK_REVOKED
    assert entry.actor.email == "admin@example.com"


@pytest.mark.django_db
def test_admin_proconnect_link_readonly_when_already_linked(admin_client, user_factory):
    linked_user = user_factory(proconnect_sub="11111111-1111-4111-8111-111111111111")
    url = reverse("admin:users_user_change", args=[linked_user.pk])

    response = admin_client.post(
        url, get_form_data(linked_user, proconnect_link_allowed="on")
    )

    assert response.status_code == 302
    linked_user.refresh_from_db()
    assert linked_user.proconnect_link_allowed is False
    assert not PermissionAuditEntry.objects.filter(target_user=linked_user).exists()


@pytest.mark.django_db
def test_admin_save_without_change_does_not_log(admin_client, user_factory):
    legacy_user = user_factory(proconnect_sub=None)
    url = reverse("admin:users_user_change", args=[legacy_user.pk])

    response = admin_client.post(url, get_form_data(legacy_user))

    assert response.status_code == 302
    assert not PermissionAuditEntry.objects.filter(target_user=legacy_user).exists()


@pytest.mark.django_db
def test_admin_permission_audit_entries_are_read_only(admin_client, user_factory):
    target = user_factory()
    entry = PermissionAuditEntry.objects.create(
        action=PermissionAuditEntry.Action.PROCONNECT_LINKED, target_user=target
    )

    changelist = admin_client.get(
        reverse("admin:users_permissionauditentry_changelist")
        + f"?target_user__id__exact={target.pk}"
    )
    assert changelist.status_code == 200

    detail_url = reverse("admin:users_permissionauditentry_change", args=[entry.pk])
    assert admin_client.get(detail_url).status_code == 200
    admin_client.post(detail_url, {"action": "proconnect_link_allowed"})
    entry.refresh_from_db()
    assert entry.action == PermissionAuditEntry.Action.PROCONNECT_LINKED

    delete_url = reverse("admin:users_permissionauditentry_delete", args=[entry.pk])
    assert admin_client.post(delete_url, {"post": "yes"}).status_code == 403
    assert PermissionAuditEntry.objects.filter(pk=entry.pk).exists()


@pytest.mark.django_db
def test_admin_user_change_page_links_permission_audit_entries(
    admin_client, user_factory
):
    target = user_factory()

    response = admin_client.get(reverse("admin:users_user_change", args=[target.pk]))

    assert response.status_code == 200
    assert f"?target_user__id__exact={target.pk}".encode() in response.content


@pytest.fixture
def dated_audit_entries(user_factory):
    from datetime import datetime
    from datetime import timezone as dt_timezone

    user = user_factory()
    entries = {}
    for day in (1, 10, 20):
        entry = UserAuditEntry.objects.create(user=user, action="login")
        UserAuditEntry.objects.filter(pk=entry.pk).update(
            created_at=datetime(2026, 3, day, 12, 0, tzinfo=dt_timezone.utc)
        )
        entries[day] = entry
    return user, entries


def audit_changelist_pks(admin_client, user, **params):
    response = admin_client.get(
        reverse("admin:users_userauditentry_changelist"),
        {"user__id__exact": user.pk, **params},
    )
    assert response.status_code == 200
    return response, {entry.pk for entry in response.context["cl"].result_list}


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("params", "expected_days"),
    [
        ({}, {1, 10, 20}),
        ({"created_at__gte": "2026-03-10"}, {10, 20}),
        ({"created_at__lte": "2026-03-10"}, {1, 10}),
        ({"created_at__gte": "2026-03-02", "created_at__lte": "2026-03-19"}, {10}),
        ({"created_at__gte": "2026-03-10", "created_at__lte": "2026-03-10"}, {10}),
        ({"created_at__gte": "", "created_at__lte": ""}, {1, 10, 20}),
    ],
)
def test_user_audit_entry_admin_date_range_filter(
    admin_client, dated_audit_entries, params, expected_days
):
    user, entries = dated_audit_entries

    _, pks = audit_changelist_pks(admin_client, user, **params)

    assert pks == {entries[day].pk for day in expected_days}


@pytest.mark.django_db
def test_user_audit_entry_admin_date_range_filter_keeps_other_params(
    admin_client, dated_audit_entries
):
    user, _ = dated_audit_entries

    response, _ = audit_changelist_pks(
        admin_client, user, action="login", created_at__gte="2026-03-10"
    )

    content = response.content.decode()
    assert 'name="created_at__gte" value="2026-03-10"' in content
    assert f'name="user__id__exact" value="{user.pk}"' in content
    assert 'name="action" value="login"' in content
    assert "Réinitialiser" in content


@pytest.mark.django_db
def test_user_audit_entry_admin_date_range_filter_invalid_date(
    admin_client, dated_audit_entries
):
    user, _ = dated_audit_entries

    response = admin_client.get(
        reverse("admin:users_userauditentry_changelist"),
        {"user__id__exact": user.pk, "created_at__gte": "pas-une-date"},
    )

    # L'admin Django redirige vers la liste avec le paramètre d'erreur `e=1`.
    assert response.status_code == 302
    assert "e=1" in response.url


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("is_active_before", "is_active_after", "expected"),
    [
        (True, False, PermissionAuditEntry.Action.USER_DEACTIVATED),
        (False, True, PermissionAuditEntry.Action.USER_ACTIVATED),
    ],
)
def test_admin_logs_is_active_change(
    admin_client, user_factory, is_active_before, is_active_after, expected
):
    target = user_factory(is_active=is_active_before, proconnect_sub=None)
    data = get_form_data(target)
    if not is_active_after:
        del data["is_active"]

    response = admin_client.post(
        reverse("admin:users_user_change", args=[target.pk]), data
    )

    assert response.status_code == 302
    entry = PermissionAuditEntry.objects.get(target_user=target)
    assert entry.action == expected
    assert entry.actor.email == "admin@example.com"


@pytest.mark.django_db
def test_user_admin_ads_manager_request_filter(
    admin_client, user_factory, ads_manager_request_factory, ads_manager
):
    accepted = user_factory(email="accepted@example.com")
    refused = user_factory(email="refused@example.com")
    without = user_factory(email="without@example.com")
    ads_manager_request_factory(accepted, ads_manager, statut=ADSManagerRequest.ACCEPTE)
    ads_manager_request_factory(refused, ads_manager, statut=ADSManagerRequest.REFUSE)

    url = reverse("admin:users_user_changelist")

    response = admin_client.get(url, {"with_adsmanagerrequest": "yes"})
    assert response.status_code == 200
    assert set(response.context["cl"].result_list) == {accepted}

    response = admin_client.get(url, {"with_adsmanagerrequest": "no"})
    assert response.status_code == 200
    results = set(response.context["cl"].result_list)
    assert accepted not in results
    assert {refused, without} <= results


@pytest.mark.django_db
def test_user_admin_proconnect_filter(admin_client, user_factory):
    linked = user_factory(
        email="linked@example.com",
        proconnect_sub="11111111-1111-4111-8111-111111111111",
    )
    legacy = user_factory(email="legacy@example.com", proconnect_sub=None)

    url = reverse("admin:users_user_changelist")

    response = admin_client.get(url, {"with_proconnect": "yes"})
    assert response.status_code == 200
    results = set(response.context["cl"].result_list)
    assert linked in results
    assert legacy not in results

    response = admin_client.get(url, {"with_proconnect": "no"})
    assert response.status_code == 200
    results = set(response.context["cl"].result_list)
    assert legacy in results
    assert linked not in results


@pytest.mark.django_db
def test_user_admin_allow_proconnect_link_action(admin_client, user_factory):
    legacy = user_factory(email="legacy@example.com", proconnect_sub=None)
    already_allowed = user_factory(
        email="allowed@example.com", proconnect_sub=None, proconnect_link_allowed=True
    )
    linked = user_factory(
        email="linked@example.com",
        proconnect_sub="11111111-1111-4111-8111-111111111111",
    )

    response = admin_client.post(
        reverse("admin:users_user_changelist"),
        {
            "action": "allow_proconnect_link",
            "_selected_action": [legacy.pk, already_allowed.pk, linked.pk],
        },
    )

    assert response.status_code == 302
    legacy.refresh_from_db()
    linked.refresh_from_db()
    assert legacy.proconnect_link_allowed is True
    assert linked.proconnect_link_allowed is False

    entries = PermissionAuditEntry.objects.all()
    assert [(e.target_user, e.action) for e in entries] == [
        (legacy, PermissionAuditEntry.Action.PROCONNECT_LINK_ALLOWED)
    ]
    assert entries[0].actor.email == "admin@example.com"


def export_user_emails(admin_client, **params):
    response = admin_client.get(reverse("admin:users_user_export_user"), params)
    assert response.status_code == 200
    assert response["Content-Type"] == "text/csv"
    lines = response.content.decode().splitlines()
    assert lines[0] == "email"
    return lines[1:]


@pytest.mark.django_db
def test_user_admin_export_user_applies_filters(
    admin_client, user_factory, ads_manager_request_factory, ads_manager
):
    gestionnaire = user_factory(email="gestionnaire@example.com")
    inactive = user_factory(email="inactive@example.com", is_active=False)
    user_factory(email="other@example.com")
    ads_manager_request_factory(
        gestionnaire, ads_manager, statut=ADSManagerRequest.ACCEPTE
    )
    ads_manager_request_factory(inactive, ads_manager, statut=ADSManagerRequest.ACCEPTE)

    assert export_user_emails(admin_client, with_adsmanagerrequest="yes") == [
        "gestionnaire@example.com",
        "inactive@example.com",
    ]
    assert export_user_emails(
        admin_client, with_adsmanagerrequest="yes", is_active__exact="1"
    ) == ["gestionnaire@example.com"]


@pytest.mark.django_db
def test_user_admin_export_user_applies_search(admin_client, user_factory):
    user_factory(email="alice@example.com")
    user_factory(email="bob@example.com")

    assert export_user_emails(admin_client, q="alice") == ["alice@example.com"]


@pytest.mark.django_db
def test_user_admin_export_user_without_filters(admin_client, user_factory):
    user_factory(email="alice@example.com")

    assert {"admin@example.com", "alice@example.com"} <= set(
        export_user_emails(admin_client)
    )


@pytest.mark.django_db
def test_user_admin_changelist_export_link_keeps_filters(admin_client):
    response = admin_client.get(
        reverse("admin:users_user_changelist"), {"with_proconnect": "yes"}
    )

    assert response.status_code == 200
    export_url = reverse("admin:users_user_export_user") + "?with_proconnect=yes"
    assert export_url.encode() in response.content
