import datetime
from pytest_django.asserts import assertQuerySetEqual

import pytest

from framework.models import WorkCycle, ObjectiveGroup, Objective, Condition, Level
from projects.models import (
    Project,
    ProjectObjective,
    ProjectObjectiveCondition,
    Commitment,
    QI,
)


@pytest.fixture
def objective_group():
    return ObjectiveGroup.objects.create(name="test_objective_group")


@pytest.fixture
def work_cycle():
    return WorkCycle.objects.create(
        name="test_work_cycle_1", timestamp=datetime.date.today()
    )


@pytest.fixture
def level():
    return Level.objects.create(name="test_level", value=1)


@pytest.fixture
def project():
    return Project.objects.create(
        name="test_project", owner="test_owner", driver="test_driver"
    )


@pytest.fixture
def objective(objective_group):
    return Objective.objects.get_or_create(
        name="test_objective", group=objective_group, weight=1
    )[0]


@pytest.fixture
def condition(level, objective):
    return Condition.objects.create(
        name="test_condition", level=level, objective=objective
    )


@pytest.fixture
def project_objective(project, objective):
    return ProjectObjective.objects.get_or_create(project=project, objective=objective)[
        0
    ]


@pytest.mark.django_db
def test_expectations_are_confirmed(project, objective):
    assert Project.objects.count() == 1
    assert Objective.objects.count() == 1
    assert ProjectObjective.objects.count() == 1


@pytest.mark.django_db
def test_new_condition_is_propagated_to_projectobjectives(project, objective, level):

    assert ProjectObjective.objects.count() == 1
    assert ProjectObjectiveCondition.objects.count() == 0
    condition = Condition.objects.create(
        name="test_condition", objective=objective, level=level
    )

    # there should be a new ProjectObjectiveCondition on project_objective, with the new Condition
    projectobjective = ProjectObjective.objects.get(
        objective=objective, project=project
    )
    assert ProjectObjectiveCondition.objects.filter(
        objective=objective, project=project, condition=condition
    ).exists()
    assert ProjectObjectiveCondition.objects.count() == 1


@pytest.mark.django_db
def test_new_objective_is_propagated_to_projects(
    objective, project, objective_group, condition
):

    assert project.projectobjective_set.count() == 1
    assert project.projectobjective_set.count() == 1
    objective = Objective.objects.create(
        name="test_objective_2", group=objective_group, weight=1
    )

    # there should be a new ProjectObjective on project, for the new Objective
    assert project.projectobjective_set.count() == 2
    assert project.projectobjective_set.filter(objective=objective).exists()


@pytest.mark.django_db
def test_new_project_acquires_projectiveconditions(
    objective, objective_group, condition
):

    project = Project.objects.create(
        name="test_project", owner="test_owner", driver="test_driver"
    )
    assert project.projectobjectivecondition_set.count() == 1
    assert project.projectobjectivecondition_set.all()[0].objective == objective


@pytest.mark.django_db
def test_new_project_acquires_commitments(
    objective, objective_group, condition, work_cycle
):

    project = Project.objects.create(
        name="test_project", owner="test_owner", driver="test_driver"
    )
    assert project.pk == 1
    assert project.commitment_set.count() == 1
    assert project.commitment_set.all()[0].objective == objective


@pytest.mark.django_db
def test_workcycle_is_propagated_to_commitments(
    work_cycle, condition, project_objective
):

    assert work_cycle.commitment_set.count() == 1
    work_cycle = WorkCycle.objects.create(
        name="test_work_cycle_2", timestamp=datetime.date.today()
    )

    # there should be a new Commitment
    assert work_cycle.commitment_set.count() == 1
    assert Commitment.objects.count() == 2
    assert work_cycle.commitment_set.filter(work_cycle=work_cycle).exists()


@pytest.mark.django_db
def test_new_objective_means_new_commitments(
    project, project_objective, objective_group, condition, work_cycle
):
    assert project.commitment_set.count() == 1
    assert work_cycle.commitment_set.count() == 1

    objective = Objective.objects.create(
        name="test_objective_2", group=objective_group, weight=1
    )

    assert project.commitment_set.count() == 2
    assert work_cycle.commitment_set.count() == 2


@pytest.mark.django_db
def test_new_condition_with_new_level_backfills_commitment(
    project, objective, condition, work_cycle
):
    # A new condition at a new level should create a matching commitment
    # for existing rows.

    assert (
        Commitment.objects.filter(
            project=project, objective=objective, work_cycle=work_cycle
        ).count()
        == 1
    )

    new_level = Level.objects.create(name="test_level_2", value=2)
    Condition.objects.create(
        name="test_condition_2", objective=objective, level=new_level
    )

    # Expected behaviour: creating a new condition/level backfills
    # commitments.
    assert Commitment.objects.filter(
        project=project,
        objective=objective,
        work_cycle=work_cycle,
        level=new_level,
    ).exists()


@pytest.mark.django_db
def test_workcycle_save_bulk_creates_qi_and_is_idempotent(django_assert_max_num_queries):
    projects = [Project.objects.create(name=f"p{i}") for i in range(5)]

    with django_assert_max_num_queries(6):
        wc = WorkCycle.objects.create(name="wc1", timestamp=datetime.date.today())

    assert QI.objects.filter(workcycle=wc).count() == len(projects)

    # Re-saving must not create duplicate QI rows or overwrite existing values
    qi = QI.objects.get(workcycle=wc, project=projects[0])
    qi.value = 42
    qi.save()

    with django_assert_max_num_queries(6):
        wc.save()

    assert QI.objects.filter(workcycle=wc).count() == len(projects)
    qi.refresh_from_db()
    assert qi.value == 42


@pytest.mark.django_db
def test_objective_save_bulk_creates_project_objectives_and_is_idempotent(
    objective_group, django_assert_max_num_queries
):
    projects = [Project.objects.create(name=f"p{i}") for i in range(5)]

    with django_assert_max_num_queries(6):
        obj = Objective.objects.create(name="obj1", group=objective_group, weight=1)

    pos = ProjectObjective.objects.filter(objective=obj)
    assert pos.count() == len(projects)
    assert all(po.level_achieved is None for po in pos)

    with django_assert_max_num_queries(6):
        obj.save()

    assert ProjectObjective.objects.filter(objective=obj).count() == len(projects)
