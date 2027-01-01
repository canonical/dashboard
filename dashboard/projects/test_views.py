import re

import pytest
import re
from urllib.parse import parse_qs, urlparse

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from framework.models import (
    AgreementStatus,
    Condition,
    Level,
    Objective,
    ObjectiveGroup,
    ProjectStatus,
    Reason,
    WorkCycle,
)
from projects.models import (
    Commitment,
    Project,
    ProjectObjective,
    ProjectObjectiveCondition,
    QI,
)


def test_toggle_condition_url_patterns():
    url = reverse("projects:action_toggle_condition", args=[1])
    assert url == "/action_toggle_condition/1"


@pytest.fixture
def objective_group():
    return ObjectiveGroup.objects.create(name="group")


@pytest.fixture
def objective(objective_group):
    return Objective.objects.create(name="objective", group=objective_group, weight=1)


@pytest.fixture
def level():
    return Level.objects.create(name="level", value=1)


@pytest.fixture
def work_cycle():
    return WorkCycle.objects.create(name="wc", timestamp="2026-01-01", is_current=True)


@pytest.fixture
def project(objective, level, work_cycle):
    return Project.objects.create(name="project")


@pytest.fixture
def condition(objective, level):
    return Condition.objects.create(name="condition", objective=objective, level=level)


@pytest.fixture
def project_objective(project, objective):
    return ProjectObjective.objects.get(project=project, objective=objective)


@pytest.fixture
def project_objective_condition(project, objective, condition):
    return ProjectObjectiveCondition.objects.get(
        project=project,
        objective=objective,
        condition=condition,
    )


@pytest.fixture
def commitment(project, objective, level, work_cycle):
    return Commitment.objects.get(
        project=project,
        objective=objective,
        level=level,
        work_cycle=work_cycle,
    )


@pytest.fixture
def reason():
    return Reason.objects.create(name="not-started", value=1)


def post_basic_form(client, project, owner=None, review_field=None, review_value=None):
    """POST the project basic form, customizing fields as needed."""
    form_data = {
        "name": project.name,
        "url": project.url,
        "group": "",
        "owner": project.owner or "",
        "driver": project.driver or "",
        "agreement_status": "",
        "last_review": "",
        "last_review_status": "",
    }
    if owner is not None:
        form_data["owner"] = owner
    if review_field is not None:
        form_data[review_field] = review_value
    url = reverse("projects:project_basic_form_save", args=[project.id])
    return client.post(url, data=form_data)


@pytest.mark.django_db
def test_project_basic_form_save_denies_unauthenticated_user(client, project):
    original_owner = project.owner
    url = reverse("projects:project_basic_form_save", args=[project.id])
    response = post_basic_form(client, project, owner="changed owner")

    project.refresh_from_db()
    assert response.status_code == 302
    assert response.url == f"{reverse('login')}?next={url}"
    assert project.owner == original_owner


@pytest.mark.django_db
def test_project_basic_form_save_denies_user_without_permission(
    client, user_without_permissions, project
):
    original_owner = project.owner
    url = reverse("projects:project_basic_form_save", args=[project.id])
    response = post_basic_form(client, project, owner="changed owner")

    project.refresh_from_db()
    assert response.status_code == 302
    assert response.url == f"{reverse('login')}?next={url}"
    assert project.owner == original_owner


@pytest.mark.django_db
def test_project_basic_form_save_allows_user_with_permission(
    client, user_can_change_project, project
):
    response = post_basic_form(client, project, owner="changed owner")

    project.refresh_from_db()
    assert response.status_code == 200
    assert project.owner == "changed owner"


@pytest.mark.django_db
def test_project_basic_form_save_sets_updated_fields_when_review_field_changes(
    client, user_can_change_project, project
):
    assert project.updated_by is None
    assert project.updated_at is None

    response = post_basic_form(
        client, project, review_field="last_review", review_value="2026-04-28"
    )

    project.refresh_from_db()
    assert response.status_code == 200
    assert project.updated_by == user_can_change_project
    assert project.updated_at is not None


@pytest.mark.django_db
def test_project_basic_form_save_does_not_set_updated_fields_when_only_non_review_field_changes(
    client, user_can_change_project, project
):
    response = post_basic_form(client, project, owner="new owner")

    project.refresh_from_db()
    assert response.status_code == 200
    assert project.updated_by is None
    assert project.updated_at is None


@pytest.mark.django_db
def test_project_basic_form_save_preserves_existing_stamp_when_non_review_field_changes(
    client, user_can_change_project, project
):
    original_time = timezone.now()
    project.updated_by = user_can_change_project
    project.updated_at = original_time
    project.save(update_fields=["updated_by", "updated_at"])

    response = post_basic_form(client, project, owner="new owner")

    project.refresh_from_db()
    assert response.status_code == 200
    assert project.updated_by == user_can_change_project
    assert project.updated_at == original_time


@pytest.mark.django_db
@pytest.mark.parametrize(
    "review_field,value_fn",
    [
        ("last_review", lambda: "2026-04-28"),
        (
            "agreement_status",
            lambda: AgreementStatus.objects.create(name="agreed").id,
        ),
        (
            "last_review_status",
            lambda: ProjectStatus.objects.create(name="green").id,
        ),
    ],
)
def test_project_basic_form_save_sets_updated_fields_for_each_review_field(
    client, user_can_change_project, project, review_field, value_fn
):
    response = post_basic_form(
        client, project, review_field=review_field, review_value=value_fn()
    )

    project.refresh_from_db()
    assert response.status_code == 200
    assert project.updated_by == user_can_change_project
    assert project.updated_at is not None


@pytest.mark.django_db
def test_action_toggle_commitment_denies_user_without_permission(
    client, user_without_permissions, commitment
):
    url = reverse("projects:action_toggle_commitment", args=[commitment.id])
    response = client.put(url)

    assert response.status_code == 302
    expected_redirect = f"{reverse('login')}?next={url}"
    assert response.url == expected_redirect


@pytest.mark.django_db
def test_action_toggle_condition_denies_user_without_permission(
    client, user_without_permissions, project_objective_condition
):
    url = (
        reverse(
            "projects:action_toggle_condition",
            args=[project_objective_condition.id],
        )
        + "?status=&target=done"
    )
    response = client.put(url)

    assert response.status_code == 302
    parsed = urlparse(response.url)
    assert parsed.path == reverse("login")
    assert parse_qs(parsed.query)["next"][0] == url


@pytest.mark.django_db
def test_action_select_reason_denies_user_without_permission(
    client, user_without_permissions, project_objective, reason
):
    url = reverse("projects:action_select_reason", args=[project_objective.id])
    response = client.generic(
        "PUT",
        url,
        data=f"ifnotstarted={reason.id}",
        content_type="application/x-www-form-urlencoded",
    )

    assert response.status_code == 302
    expected_redirect = f"{reverse('login')}?next={url}"
    assert response.url == expected_redirect


@pytest.mark.django_db
def test_action_toggle_commitment_rejects_non_put_method(
    client, user_can_change_commitment, commitment
):
    url = reverse("projects:action_toggle_commitment", args=[commitment.id])
    response = client.get(url)

    assert response.status_code == 405


@pytest.mark.django_db
def test_action_toggle_commitment_allows_authorized_put_and_updates_commitment(
    client, user_can_change_commitment, commitment
):
    assert commitment.committed is False

    url = reverse("projects:action_toggle_commitment", args=[commitment.id])
    response = client.put(url)

    commitment.refresh_from_db()
    assert response.status_code == 200
    assert commitment.committed is True
    assert response["HX-Trigger-After-Swap"] == "updateCommitment"


@pytest.mark.django_db
def test_action_toggle_condition_rejects_non_put_method(
    client, user_can_change_projectobjectivecondition, project_objective_condition
):
    url = (
        reverse(
            "projects:action_toggle_condition",
            args=[project_objective_condition.id],
        )
        + "?status=&target=done"
    )
    response = client.get(url)

    assert response.status_code == 405


@pytest.mark.django_db
def test_action_toggle_condition_allows_authorized_put_and_updates_status(
    client, user_can_change_projectobjectivecondition, project_objective_condition
):
    assert project_objective_condition.status == ""

    url = (
        reverse(
            "projects:action_toggle_condition",
            args=[project_objective_condition.id],
        )
        + "?status=&target=done"
    )
    response = client.put(url)

    project_objective_condition.refresh_from_db()
    assert response.status_code == 200
    assert project_objective_condition.status == "DO"
    assert "HX-Trigger-After-Swap" in response


@pytest.mark.django_db
def test_action_select_reason_rejects_non_put_method(
    client, user_can_change_projectobjective, project_objective
):
    url = reverse("projects:action_select_reason", args=[project_objective.id])
    response = client.get(url)

    assert response.status_code == 405


@pytest.mark.django_db
def test_action_select_reason_allows_authorized_put_and_sets_reason(
    client, user_can_change_projectobjective, project_objective, reason
):
    assert project_objective.unstarted_reason is None

    url = reverse("projects:action_select_reason", args=[project_objective.id])
    response = client.generic(
        "PUT",
        url,
        data=f"ifnotstarted={reason.id}",
        content_type="application/x-www-form-urlencoded",
    )

    project_objective.refresh_from_db()
    assert response.status_code == 200
    assert project_objective.unstarted_reason_id == reason.id


@pytest.mark.django_db
def test_project_list_renders_qi_history_current_qi_and_levels(
    client, user_without_permissions, objective, project, project_objective, work_cycle
):
    second_work_cycle = WorkCycle.objects.create(
        name="wc-2", timestamp="2026-02-01", is_current=False
    )
    QI.objects.update_or_create(
        project=project,
        workcycle=work_cycle,
        defaults={"value": 3},
    )
    QI.objects.update_or_create(
        project=project,
        workcycle=second_work_cycle,
        defaults={"value": 5},
    )

    level_for_display = Level.objects.create(name="LEVEL-ASSERT-ONLY", value=7)
    ProjectObjective.objects.filter(id=project_objective.id).update(
        level_achieved=level_for_display
    )

    response = client.get(reverse("projects:project_list"))
    content = response.content.decode()

    assert response.status_code == 200
    assert "<td>3</td>" in content
    assert "<td>5</td>" in content
    assert ">7</a></td>" in content
    assert "LEVEL-ASSERT-ONLY" in content


@pytest.mark.django_db
def test_project_detail_readonly_user_sees_plain_data_without_form_widgets(
    client, user_without_permissions, project
):
    url = reverse("projects:project", kwargs={"id": project.id})
    response = client.get(url)

    assert response.status_code == 200
    content = response.content.decode()
    assert "hx-post" not in content
    assert "id_name" not in content
    assert "id_group" not in content
    assert "id_last_review" not in content


@pytest.mark.django_db
def test_project_detail_shows_email(client, user_can_change_project, project):
    # Ensure the user has an email address.
    user_can_change_project.email = "user@example.com"
    user_can_change_project.save(update_fields=["email"])

    # The banner shows the email address.
    url = reverse("projects:project", kwargs={"id": project.id})
    response = client.get(url)

    assert response.status_code == 200
    content = response.content.decode()
    assert "Logged in as user@example.com" in content
    assert f"Logged in as {user_can_change_project.username}" not in content

    # The audit trail shows the email address of the user who updated the project.
    response = post_basic_form(
        client, project, review_field="last_review", review_value="2026-04-28"
    )

    project.refresh_from_db()
    assert response.status_code == 200
    updated_on = project.updated_at.date().isoformat()
    # The template puts the name and date on separate lines; HTML collapses
    # the whitespace when rendering, so normalize it before asserting.
    content = re.sub(r"\s+", " ", response.content.decode())
    assert f"user@example.com ({updated_on})" in content
    assert f"{user_can_change_project.username} ({updated_on})" not in content


@pytest.mark.django_db
def test_project_detail_shows_username_when_no_email(
    client, user_can_change_project, project
):
    # Ensure the user has no email address.
    user_can_change_project.email = ""
    user_can_change_project.save(update_fields=["email"])

    # The banner shows the username.
    url = reverse("projects:project", kwargs={"id": project.id})
    response = client.get(url)

    assert response.status_code == 200
    content = response.content.decode()
    assert f"Logged in as {user_can_change_project.username}" in content

    # The audit trail shows the username of the user who updated the project.
    response = post_basic_form(
        client, project, review_field="last_review", review_value="2026-04-28"
    )

    project.refresh_from_db()
    assert response.status_code == 200
    updated_on = project.updated_at.date().isoformat()
    # The template puts the name and date on separate lines; HTML collapses
    # the whitespace when rendering, so normalize it before asserting.
    content = re.sub(r"\s+", " ", response.content.decode())
    assert f"{user_can_change_project.username} ({updated_on})" in content


@pytest.mark.django_db
def test_project_detail_edit_user_sees_form_widgets(
    client, user_can_change_project, project
):
    url = reverse("projects:project", kwargs={"id": project.id})
    response = client.get(url)

    assert response.status_code == 200
    content = response.content.decode()
    assert "hx-post" in content
    assert 'id="id_name"' in content
    assert 'id="id_group"' in content


@pytest.mark.django_db
def test_project_list_excludes_future_workcycle_columns(
    client, user_without_permissions, project
):
    past_wc = WorkCycle.objects.create(name="Past Cycle", timestamp="2026-01-01")
    future_wc = WorkCycle.objects.create(name="Future Cycle", timestamp="2099-01-01")

    url = reverse("projects:project_list")
    response = client.get(url)

    assert response.status_code == 200
    content = response.content.decode()
    assert past_wc.name in content
    assert future_wc.name not in content


# Check that the project list and project detail pages are correctly public/private,
# depending on whether OIDC is configured.


@pytest.mark.django_db
@override_settings(FORCE_LOGIN=False)
def test_no_login_project_list(client):
    url = reverse("projects:project_list")
    response = client.get(url)
    assert response.status_code == 200


@pytest.mark.django_db
@override_settings(FORCE_LOGIN=True)
def test_force_login_project_list(client):
    url = reverse("projects:project_list")
    response = client.get(url)
    assert response.status_code == 302
    expected_redirect = f"{reverse('login')}?next={url}"
    assert response.url == expected_redirect


@pytest.mark.django_db
@override_settings(FORCE_LOGIN=True)
def test_force_login_project_list_with_user(client, user_without_permissions):
    url = reverse("projects:project_list")
    response = client.get(url)
    assert response.status_code == 200


@pytest.mark.django_db
@override_settings(FORCE_LOGIN=False)
def test_no_login_project_detail(client, project):
    url = reverse("projects:project", kwargs={"id": project.id})
    response = client.get(url)
    assert response.status_code == 200


@pytest.mark.django_db
@override_settings(FORCE_LOGIN=True)
def test_force_login_project_detail(client, project):
    url = reverse("projects:project", kwargs={"id": project.id})
    response = client.get(url)
    assert response.status_code == 302
    expected_redirect = f"{reverse('login')}?next={url}"
    assert response.url == expected_redirect


@pytest.mark.django_db
@override_settings(FORCE_LOGIN=True)
def test_force_login_project_detail_with_user(
    client, user_without_permissions, project
):
    url = reverse("projects:project", kwargs={"id": project.id})
    response = client.get(url)
    assert response.status_code == 200


@pytest.mark.django_db
@override_settings(FORCE_LOGIN=False)
def test_status_projects_commitment_returns_404_for_unknown_id(client):
    url = reverse("projects:status_projects_commitment", kwargs={"project_id": 999999})
    response = client.get(url)
    assert response.status_code == 404


@pytest.mark.django_db
@override_settings(FORCE_LOGIN=False)
def test_no_login_status_projects_commitment(client, project):
    url = reverse(
        "projects:status_projects_commitment", kwargs={"project_id": project.id}
    )
    response = client.get(url)
    assert response.status_code == 200


@pytest.mark.django_db
@override_settings(FORCE_LOGIN=True)
def test_force_login_status_projects_commitment(client, project):
    url = reverse(
        "projects:status_projects_commitment", kwargs={"project_id": project.id}
    )
    response = client.get(url)
    assert response.status_code == 302
    assert response.url == f"{reverse('login')}?next={url}"


@pytest.mark.django_db
@override_settings(FORCE_LOGIN=True)
def test_force_login_status_projects_commitment_with_user(
    client, user_without_permissions, project
):
    url = reverse(
        "projects:status_projects_commitment", kwargs={"project_id": project.id}
    )
    response = client.get(url)
    assert response.status_code == 200


@pytest.mark.django_db
@override_settings(FORCE_LOGIN=False)
def test_status_projectobjective_returns_404_for_unknown_id(client):
    url = reverse(
        "projects:status_projectobjective",
        kwargs={"projectobjective_id": 999999},
    )
    response = client.get(url)
    assert response.status_code == 404


@pytest.mark.django_db
@override_settings(FORCE_LOGIN=False)
def test_no_login_status_projectobjective(client, project_objective):
    url = reverse(
        "projects:status_projectobjective",
        kwargs={"projectobjective_id": project_objective.id},
    )
    response = client.get(url)
    assert response.status_code == 200


@pytest.mark.django_db
@override_settings(FORCE_LOGIN=True)
def test_force_login_status_projectobjective(client, project_objective):
    url = reverse(
        "projects:status_projectobjective",
        kwargs={"projectobjective_id": project_objective.id},
    )
    response = client.get(url)
    assert response.status_code == 302
    assert response.url == f"{reverse('login')}?next={url}"


@pytest.mark.django_db
@override_settings(FORCE_LOGIN=True)
def test_force_login_status_projectobjective_with_user(
    client, user_without_permissions, project_objective
):
    url = reverse(
        "projects:status_projectobjective",
        kwargs={"projectobjective_id": project_objective.id},
    )
    response = client.get(url)
    assert response.status_code == 200


@pytest.mark.django_db
@override_settings(FORCE_LOGIN=False)
def test_status_dashboardprojectobjective_returns_404_for_unknown_id(client):
    url = reverse(
        "projects:status_dashboardprojectobjective",
        kwargs={"projectobjective_id": 999999},
    )
    response = client.get(url)
    assert response.status_code == 404


@pytest.mark.django_db
@override_settings(FORCE_LOGIN=False)
def test_no_login_status_dashboardprojectobjective(client, project_objective):
    url = reverse(
        "projects:status_dashboardprojectobjective",
        kwargs={"projectobjective_id": project_objective.id},
    )
    response = client.get(url)
    assert response.status_code == 200


@pytest.mark.django_db
@override_settings(FORCE_LOGIN=True)
def test_force_login_status_dashboardprojectobjective(client, project_objective):
    url = reverse(
        "projects:status_dashboardprojectobjective",
        kwargs={"projectobjective_id": project_objective.id},
    )
    response = client.get(url)
    assert response.status_code == 302
    assert response.url == f"{reverse('login')}?next={url}"


@pytest.mark.django_db
@override_settings(FORCE_LOGIN=True)
def test_force_login_status_dashboardprojectobjective_with_user(
    client, user_without_permissions, project_objective
):
    url = reverse(
        "projects:status_dashboardprojectobjective",
        kwargs={"projectobjective_id": project_objective.id},
    )
    response = client.get(url)
    assert response.status_code == 200


# --- commitment-checkbox rendering in the objectives matrix ---


def _make_levels():
    return [
        Level.objects.create(name=f"L{value}", value=value) for value in (1, 2, 3)
    ]


def _checkbox_ids(html):
    return set(re.findall(r'data-testid="toggle_commitment_(\d+)"', html))


def _checked(html, commitment):
    match = re.search(
        rf'id="commitment-{commitment.id}".*?</td>', html, re.DOTALL
    )
    assert match, f"commitment {commitment.id} not rendered"
    return "checked" in match.group(0)


@pytest.mark.django_db
def test_project_detail_renders_commitments_per_condition_level_after_new_work_cycle(
    client, user_can_change_commitment, objective_group
):
    """Regression: objectives with conditions at only some levels mispair
    conditions with commitments for work cycles added after the project
    existed (dense commitments vs sparse commitments)."""
    l1, l2, l3 = _make_levels()
    cycle_a = WorkCycle.objects.create(
        name="cycle-a", timestamp="2026-01-01", is_current=True
    )
    objective = Objective.objects.create(
        name="objective", group=objective_group, weight=1
    )
    project = Project.objects.create(name="project")

    # conditions exist at L1 and L3 only; there is no condition at L2.
    # the third condition's name sorts between the other levels' conditions,
    # which breaks regroup's consecutive-grouping unless the queryset is
    # ordered by level
    condition_l1 = Condition.objects.create(
        name="m-condition", objective=objective, level=l1
    )
    condition_l3 = Condition.objects.create(
        name="a-condition", objective=objective, level=l3
    )
    Condition.objects.create(name="z-condition", objective=objective, level=l1)

    # a work cycle added later: commitments created only at levels with conditions
    cycle_b = WorkCycle.objects.create(name="cycle-b", timestamp="2026-06-01")

    def commitment(work_cycle, level):
        return Commitment.objects.get(
            project=project, objective=objective, work_cycle=work_cycle, level=level
        )

    a_l1 = commitment(cycle_a, l1)
    b_l1 = commitment(cycle_b, l1)
    a_l3 = commitment(cycle_a, l3)
    b_l3 = commitment(cycle_b, l3)
    a_l2 = commitment(cycle_a, l2)  # dense commitment at condition-less level

    a_l3.committed = True
    a_l3.save(update_fields=["committed"])
    a_l2.committed = True
    a_l2.save(update_fields=["committed"])

    url = reverse("projects:project", kwargs={"id": project.id})
    response = client.get(url)
    html = response.content.decode()

    rendered = _checkbox_ids(html)
    for expected in (a_l1, b_l1, a_l3, b_l3):
        assert str(expected.id) in rendered, (
            f"commitment {expected} (id={expected.id}) missing from render"
        )
    # commitments at levels where the objective has no condition must not render
    assert str(a_l2.id) not in rendered
    # one level row per level, even when same-level conditions are separated
    # by another level in name order
    assert html.count('class="level"') == 2
    assert html.count(f">{l1.name}</td>") == 1
    # the L3 cycle-a cell reflects that commitment's own state
    assert _checked(html, a_l3)
    assert not _checked(html, a_l1)
    assert not _checked(html, b_l3)


@pytest.mark.django_db
@pytest.mark.parametrize("level_value", [1, 3])
def test_project_detail_renders_only_levels_with_conditions(
    client, user_can_change_commitment, objective_group, level_value
):
    """An objective with a condition at a single level renders exactly one
    level row bound to that level's commitments, even when dense commitments
    exist at earlier or later levels."""
    levels = {level.value: level for level in _make_levels()}
    target_level = levels[level_value]
    WorkCycle.objects.create(name="cycle-a", timestamp="2026-01-01", is_current=True)
    objective = Objective.objects.create(
        name="single-level objective", group=objective_group, weight=1
    )
    project = Project.objects.create(name="project")
    Condition.objects.create(
        name=f"condition l{level_value}", objective=objective, level=target_level
    )
    WorkCycle.objects.create(name="cycle-b", timestamp="2026-06-01")

    commitments = Commitment.objects.filter(project=project, objective=objective)
    assert commitments.count() == 4  # 3 dense levels for cycle-a + target_level for cycle-b

    url = reverse("projects:project", kwargs={"id": project.id})
    response = client.get(url)
    html = response.content.decode()

    rendered = _checkbox_ids(html)
    assert rendered == {str(c.id) for c in commitments.filter(level=target_level)}
