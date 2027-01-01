from collections import namedtuple
from datetime import date, timedelta
from itertools import groupby

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.db.models import Sum, Count, F, Q
from django.utils.functional import cached_property

from framework.models import (
    Reason,
    Condition,
    Level,
    Objective,
    ProjectStatus,
    AgreementStatus,
    WorkCycle,
)

# One renderable commitment matrix cell: its coordinates and whether a
# Commitment row exists for that (project, objective, level, work_cycle).
CommitmentCell = namedtuple("CommitmentCell", ["level", "work_cycle", "committed"])


class ProjectGroup(models.Model):
    name = models.CharField(max_length=200, unique=True)

    def __str__(self):
        return self.name

    class Meta:
        ordering = ["name"]


class Project(models.Model):
    name = models.CharField(max_length=200, unique=True)
    url = models.URLField(blank=True, default="")
    group = models.ForeignKey(
        ProjectGroup, null=True, blank=True, on_delete=models.SET_NULL
    )
    owner = models.CharField(
        help_text="Usually the engineering manager or director",
        max_length=200,
        blank=True,
        null=True,
    )
    driver = models.CharField(
        help_text="Usually a technical author", max_length=200, blank=True, null=True
    )
    objectives = models.ManyToManyField(Objective, through="ProjectObjective")
    last_review = models.DateField(null=True, blank=True)
    last_review_status = models.ForeignKey(
        ProjectStatus, null=True, blank=True, on_delete=models.SET_NULL
    )
    agreement_status = models.ForeignKey(
        AgreementStatus, null=True, blank=True, on_delete=models.SET_NULL
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    updated_at = models.DateTimeField(null=True, blank=True)
    current_qi = models.PositiveSmallIntegerField(default=0)

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        is_new = self._state.adding
        super().save(*args, **kwargs)
        if not is_new:
            return

        # Propagate existing Objectives, Conditions, and WorkCycles to the new Project in bulk.
        objective_ids = list(Objective.objects.values_list("id", flat=True))
        if objective_ids:
            ProjectObjective.objects.bulk_create(
                [
                    ProjectObjective(project=self, objective_id=objective_id)
                    for objective_id in objective_ids
                ],
                ignore_conflicts=True,
            )

        condition_ids = list(Condition.objects.values_list("id", flat=True))
        if condition_ids:
            ProjectObjectiveCondition.objects.bulk_create(
                [
                    ProjectObjectiveCondition(project=self, condition_id=condition_id)
                    for condition_id in condition_ids
                ],
                ignore_conflicts=True,
            )

        work_cycle_ids = list(WorkCycle.objects.values_list("id", flat=True))
        if work_cycle_ids:
            QI.objects.bulk_create(
                [
                    QI(workcycle_id=work_cycle_id, project=self)
                    for work_cycle_id in work_cycle_ids
                ],
                ignore_conflicts=True,
            )

    def get_absolute_url(self):
        return reverse("projects:project", kwargs={"id": self.id})

    def expectations_review_status(self):
        if self.review_freshness() in ("overdue", "unacceptable"):
            return "Unreviewed"
        else:
            return self.last_review_status

    @property
    def quality_indicator(self):
        result = self.projectobjective_set.filter(
            level_achieved__isnull=False
        ).aggregate(total=Sum(F("level_achieved__value") * F("objective__weight")))
        return result["total"] or 0

    def quality_history(self):
        return QI.objects.filter(project=self)

    def review_freshness(self):
        # consider using the database to define these values instead

        if self.last_review:
            if date.today() - self.last_review < timedelta(days=31):
                return "new"
            elif date.today() - self.last_review < timedelta(days=93):
                return "acceptable"
            elif date.today() - self.last_review < timedelta(days=186):
                return "overdue"
            else:
                return "unacceptable"

    class Meta:
        ordering = ["group", "name"]


class ProjectObjective(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    objective = models.ForeignKey(Objective, on_delete=models.CASCADE)
    unstarted_reason = models.ForeignKey(
        Reason,
        on_delete=models.SET_NULL,
        help_text="Will be overridden by <em>Status</em> if appropriate",
        null=True,
        blank=True,
    )
    level_achieved = models.ForeignKey(Level, null=True, on_delete=models.SET_NULL)

    def __str__(self):
        return " > ".join((self.project.name, self.objective.name))

    def save(self, *args, **kwargs):
        self.level_achieved = self.achieved_level
        super().save(*args, **kwargs)

    @cached_property
    def achieved_level(self):
        levels = (
            Level.objects.filter(condition__objective=self.objective)
            .distinct()
            .annotate(
                undone_count=Count(
                    "condition__projectobjectivecondition",
                    filter=Q(
                        condition__projectobjectivecondition__project=self.project,
                        condition__projectobjectivecondition__status__in=["", "CA"],
                    ),
                )
            )
            .order_by("value")
        )

        level_achieved = None
        for level in levels:
            if (
                level.undone_count
            ):  # first level with any undone condition stops progress
                return level_achieved
            level_achieved = level
        return level_achieved

    @cached_property
    def status(self):
        return self.level_achieved or self.unstarted_reason

    def name(self):
        return self.objective.name

    def description(self):
        return self.objective.description

    def projectobjectiveconditions(self):
        # ordered by level so templates can regroup on level reliably
        # filter on the id attributes so building the matrix doesn't fetch
        # the project and objective again
        return ProjectObjectiveCondition.objects.filter(
            project_id=self.project_id, condition__objective_id=self.objective_id
        ).order_by("condition__level__value", "condition__name")

    def commitments(self):
        return Commitment.objects.filter(project=self.project, objective=self.objective)

    def commitment_matrix(self, work_cycles, commitments=None):
        """Rows of (level, conditions at that level, cells) for the detail page.

        Levels come from this objective's conditions, so levels without
        conditions get no row. Each cell is a CommitmentCell aligned
        positionally with work_cycles.
        """
        if commitments is None:
            commitments = self.commitments()
        committed_keys = {
            (c.objective_id, c.level_id, c.work_cycle_id)
            for c in commitments
            if c.project_id == self.project_id and c.objective_id == self.objective_id
        }
        rows = []
        conditions = self.projectobjectiveconditions().select_related(
            "condition", "condition__level"
        )
        for level, level_conditions in groupby(conditions, key=lambda poc: poc.level()):
            rows.append(
                (
                    level,
                    list(level_conditions),
                    [
                        CommitmentCell(
                            level,
                            wc,
                            (self.objective_id, level.id, wc.id) in committed_keys,
                        )
                        for wc in work_cycles
                    ],
                )
            )
        return rows

    class Meta:
        ordering = ["project", "objective"]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "objective"], name="unique_project_objective"
            )
        ]


class ProjectObjectiveCondition(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    condition = models.ForeignKey(Condition, on_delete=models.CASCADE)

    STATUS_CHOICES = {
        "NA": "not-applicable",
        "CA": "candidate",
        "DO": "done",
        "": "none",
    }

    status = models.CharField(
        max_length=2,
        choices=STATUS_CHOICES,
        default="",
    )

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        self.projectobjective().save()

    def projectobjective(self):
        return ProjectObjective.objects.get(
            project=self.project, objective=self.condition.objective
        )

    def commitments(self):
        return Commitment.objects.filter(
            project=self.project,
            objective=self.condition.objective,
            level=self.level(),
        )

    def level(self):
        return self.condition.level

    def __str__(self):
        return " > ".join(
            (self.project.name, self.condition.objective.name, self.condition.name)
        )

    def name(self):
        return self.condition.name

    class Meta:
        ordering = ["project", "condition"]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "condition"],
                name="unique_project_condition",
            )
        ]


class Commitment(models.Model):
    # records a commitment, to a level of an objective of a project, for a particular work cycle.
    # A row exists only where the project is committed; absence means not committed.

    work_cycle = models.ForeignKey(WorkCycle, on_delete=models.CASCADE)
    project = models.ForeignKey("Project", on_delete=models.CASCADE)
    objective = models.ForeignKey(Objective, on_delete=models.CASCADE)
    level = models.ForeignKey(Level, on_delete=models.CASCADE)

    def __str__(self):
        return " > ".join(
            (
                self.project.name,
                self.objective.name,
                self.level.name,
                self.work_cycle.name,
            )
        )

    def projectobjective(self):
        return ProjectObjective.objects.get(
            project=self.project, objective=self.objective
        )

    def met(self):
        if self.projectobjective().achieved_level:
            return self.projectobjective().achieved_level.value >= self.level.value

    class Meta:
        ordering = [
            "objective",
            "level",
            "work_cycle",
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "objective", "work_cycle", "level"],
                name="unique_level_attributes",
            )
        ]


class QI(models.Model):
    # a snapshot of a project's quality indication per WorkCycle
    project = models.ForeignKey("Project", on_delete=models.CASCADE)
    workcycle = models.ForeignKey(WorkCycle, on_delete=models.CASCADE)
    value = models.SmallIntegerField(default=0)

    def __str__(self):
        return " > ".join(
            (
                self.project.name,
                self.workcycle.name,
            )
        )

    class Meta:
        verbose_name = "Quality indicator"
        ordering = ["project__name", "workcycle"]


def recalculate_projectobjectives(objective_ids):
    """Recalculate level_achieved in bulk for all ProjectObjectives of objective_ids."""
    objective_ids = set(objective_ids)
    if not objective_ids:
        return

    levels_by_objective = {}
    for objective_id, level_id in (
        Condition.objects.filter(objective_id__in=objective_ids)
        .values_list("objective_id", "level_id")
        .distinct()
        .order_by("level__value")
    ):
        levels_by_objective.setdefault(objective_id, []).append(level_id)

    undone = set(
        ProjectObjectiveCondition.objects.filter(
            condition__objective_id__in=objective_ids,
            status__in=["", "CA"],
        )
        .values_list("project_id", "condition__objective_id", "condition__level_id")
        .distinct()
    )

    to_update = []
    for po in ProjectObjective.objects.filter(objective_id__in=objective_ids):
        achieved_id = None
        for level_id in levels_by_objective.get(po.objective_id, ()):
            if (po.project_id, po.objective_id, level_id) in undone:
                break
            achieved_id = level_id
        if po.level_achieved_id != achieved_id:
            po.level_achieved_id = achieved_id
            to_update.append(po)

    if to_update:
        ProjectObjective.objects.bulk_update(to_update, ["level_achieved"])


def prune_orphan_commitments(objective_id, level_id):
    """Delete Commitment rows at (objective_id, level_id) if no Condition remains there."""
    if not Condition.objects.filter(
        objective_id=objective_id, level_id=level_id
    ).exists():
        Commitment.objects.filter(
            objective_id=objective_id, level_id=level_id
        ).delete()
