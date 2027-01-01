import datetime
from pytest_django.asserts import assertQuerySetEqual

import pytest

from framework.models import WorkCycle, ObjectiveGroup, Objective, Condition, Level
from projects.models import (
    Project,
    ProjectObjective,
    ProjectObjectiveCondition,
    Commitment,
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
        project=project, condition=condition
    ).exists()
    assert list(projectobjective.projectobjectiveconditions()) == [
        ProjectObjectiveCondition.objects.get(project=project, condition=condition)
    ]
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
    assert project.projectobjectivecondition_set.all()[0].condition.objective == objective


@pytest.mark.django_db
def test_new_project_does_not_create_commitments(
    objective, objective_group, condition, work_cycle
):
    project = Project.objects.create(
        name="test_project", owner="test_owner", driver="test_driver"
    )
    assert project.pk == 1
    assert project.commitment_set.count() == 0


@pytest.mark.django_db
def test_new_workcycle_does_not_create_commitments(
    work_cycle, condition, project_objective
):
    assert Commitment.objects.count() == 0
    work_cycle_2 = WorkCycle.objects.create(
        name="test_work_cycle_2", timestamp=datetime.date.today()
    )
    assert work_cycle_2.commitment_set.count() == 0
    assert Commitment.objects.count() == 0


@pytest.mark.django_db
def test_new_objective_does_not_create_commitments(
    project, project_objective, objective_group, condition, work_cycle
):
    assert Commitment.objects.count() == 0
    Objective.objects.create(
        name="test_objective_2", group=objective_group, weight=1
    )
    assert Commitment.objects.count() == 0


@pytest.mark.django_db
def test_new_condition_does_not_create_commitments(
    project, objective, condition, work_cycle
):
    assert Commitment.objects.count() == 0
    new_level = Level.objects.create(name="test_level_2", value=2)
    Condition.objects.create(
        name="test_condition_2", objective=objective, level=new_level
    )
    assert Commitment.objects.count() == 0


@pytest.mark.django_db
def test_saving_existing_models_runs_no_cascade_queries(
    project, objective, condition, work_cycle, django_assert_num_queries
):
    project.owner = "updated_owner"
    with django_assert_num_queries(1):
        project.save()

    work_cycle.name = "updated_work_cycle"
    with django_assert_num_queries(1):
        work_cycle.save()

    objective.description = "updated_description"
    with django_assert_num_queries(1):
        objective.save()


@pytest.mark.django_db
def test_creating_models_uses_constant_bulk_queries(
    objective_group, django_assert_num_queries
):
    lvl1 = Level.objects.create(name="L1", value=1)
    lvl2 = Level.objects.create(name="L2", value=2)
    for i in range(4):
        WorkCycle.objects.create(
            name=f"wc_{i}", timestamp=datetime.date(2026, 1, i + 1)
        )
    for i in range(4):
        obj = Objective.objects.create(
            name=f"obj_{i}", group=objective_group, weight=1
        )
        for j in range(3):
            Condition.objects.create(
                name=f"cond_{i}_{j}", objective=obj, level=lvl1 if j < 2 else lvl2
            )
    for i in range(3):
        Project.objects.create(name=f"proj_{i}")

    # Creating a Project uses constant bulk queries (not proportional to 4 objectives * 3 conditions + 4 cycles).
    with django_assert_num_queries(7):
        Project.objects.create(name="proj_new")

    # Creating a WorkCycle bulk-creates QI for all 4 projects in 3 queries.
    with django_assert_num_queries(3):
        WorkCycle.objects.create(name="wc_new", timestamp=datetime.date(2027, 1, 1))

    # Creating an Objective bulk-creates ProjectObjective for all 4 projects in 3 queries.
    with django_assert_num_queries(3):
        new_obj = Objective.objects.create(
            name="obj_new", group=objective_group, weight=1
        )

    # Creating a Condition bulk-creates ProjectObjectiveCondition + batched level recalculation.
    with django_assert_num_queries(6):
        Condition.objects.create(name="cond_new", objective=new_obj, level=lvl1)


@pytest.mark.django_db
def test_creating_condition_recalculates_achieved_level(
    project, objective, level
):
    c1 = Condition.objects.create(name="c1", objective=objective, level=level)
    poc1 = ProjectObjectiveCondition.objects.get(project=project, condition=c1)
    poc1.status = "DO"
    poc1.save()

    po = ProjectObjective.objects.get(project=project, objective=objective)
    assert po.level_achieved == level

    # Adding a second (undone) condition at the same level lowers level_achieved back to None.
    Condition.objects.create(name="c2", objective=objective, level=level)
    po.refresh_from_db()
    assert po.level_achieved is None


@pytest.mark.django_db
def test_moving_condition_to_another_objective_updates_list_levels_and_commitments(
    project, objective, objective_group, level, work_cycle
):
    dest_objective = Objective.objects.create(
        name="dest_objective", group=objective_group, weight=1
    )
    c1 = Condition.objects.create(name="c1", objective=objective, level=level)
    c2 = Condition.objects.create(name="c2", objective=dest_objective, level=level)

    poc2 = ProjectObjectiveCondition.objects.get(project=project, condition=c2)
    poc2.status = "DO"
    poc2.save()

    Commitment.objects.create(
        project=project, objective=objective, level=level, work_cycle=work_cycle
    )

    dest_po = ProjectObjective.objects.get(project=project, objective=dest_objective)
    assert dest_po.level_achieved == level

    # Move undone c1 from objective -> dest_objective.
    c1.objective = dest_objective
    c1.save()

    src_po = ProjectObjective.objects.get(project=project, objective=objective)
    dest_po.refresh_from_db()

    # Rendered condition lists follow condition.objective automatically.
    assert list(src_po.projectobjectiveconditions()) == []
    assert set(dest_po.projectobjectiveconditions().values_list("condition_id", flat=True)) == {
        c1.id,
        c2.id,
    }
    # Destination loses achieved_level because c1 is undone.
    assert dest_po.level_achieved is None
    # Source commitment at (objective, level) is pruned because no conditions remain there.
    assert not Commitment.objects.filter(
        project=project, objective=objective, level=level
    ).exists()


@pytest.mark.django_db
def test_changing_condition_level_recalculates_levels_and_prunes_commitments(
    project, objective, level, work_cycle
):
    level2 = Level.objects.create(name="level_2", value=2)
    c1 = Condition.objects.create(name="c1", objective=objective, level=level)
    c2 = Condition.objects.create(name="c2", objective=objective, level=level2)

    poc2 = ProjectObjectiveCondition.objects.get(project=project, condition=c2)
    poc2.status = "DO"
    poc2.save()

    Commitment.objects.create(
        project=project, objective=objective, level=level, work_cycle=work_cycle
    )

    po = ProjectObjective.objects.get(project=project, objective=objective)
    assert po.level_achieved is None

    # Move undone c1 from level -> level2; level now has zero conditions.
    c1.level = level2
    c1.save()

    po.refresh_from_db()
    assert po.level_achieved is None
    assert not Commitment.objects.filter(
        project=project, objective=objective, level=level
    ).exists()

    # Mark c1 done -> level2 achieved.
    poc1 = ProjectObjectiveCondition.objects.get(project=project, condition=c1)
    poc1.status = "DO"
    poc1.save()
    po.refresh_from_db()
    assert po.level_achieved == level2


@pytest.mark.django_db
def test_deleting_condition_recalculates_levels_and_prunes_commitments(
    project, objective, level, work_cycle
):
    c1 = Condition.objects.create(name="c1", objective=objective, level=level)
    c2 = Condition.objects.create(name="c2", objective=objective, level=level)

    poc1 = ProjectObjectiveCondition.objects.get(project=project, condition=c1)
    poc1.status = "DO"
    poc1.save()

    Commitment.objects.create(
        project=project, objective=objective, level=level, work_cycle=work_cycle
    )

    po = ProjectObjective.objects.get(project=project, objective=objective)
    assert po.level_achieved is None

    # Deleting the undone c2 makes level achieved, and commitment stays because c1 remains.
    c2.delete()
    po.refresh_from_db()
    assert po.level_achieved == level
    assert Commitment.objects.filter(
        project=project, objective=objective, level=level
    ).exists()

    # Deleting the last condition c1 resets level_achieved to None and prunes the commitment.
    c1.delete()
    po.refresh_from_db()
    assert po.level_achieved is None
    assert not Commitment.objects.filter(
        project=project, objective=objective, level=level
    ).exists()
