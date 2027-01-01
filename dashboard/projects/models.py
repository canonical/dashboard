from datetime import date, timedelta
import logging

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

logger = logging.getLogger(__name__)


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
        super().save(*args, **kwargs)

        # when a new Project is added propagate it to all existing Objectives
        missing_objective_ids = list(
            Objective.objects.exclude(project=self).values_list("id", flat=True)
        )
        if missing_objective_ids:
            ProjectObjective.objects.bulk_create(
                [
                    ProjectObjective(project=self, objective_id=objective_id)
                    for objective_id in missing_objective_ids
                ],
                ignore_conflicts=True,
            )
            ProjectObjectiveCondition.objects.bulk_create(
                [
                    ProjectObjectiveCondition(
                        project=self,
                        objective_id=objective_id,
                        condition_id=condition_id,
                    )
                    for condition_id, objective_id in Condition.objects.filter(
                        objective_id__in=missing_objective_ids
                    ).values_list("id", "objective_id")
                ],
                ignore_conflicts=True,
            )

        # make sure there's a QI object for this Project for each WorkCycle
        existing_workcycle_ids = set(
            QI.objects.filter(project=self).values_list("workcycle_id", flat=True)
        )
        QI.objects.bulk_create(
            [
                QI(workcycle_id=work_cycle_id, project=self)
                for work_cycle_id in WorkCycle.objects.exclude(
                    id__in=existing_workcycle_ids
                ).values_list("id", flat=True)
            ]
        )

        # make sure there is a Commitment for each WorkCycle/Level/Objective for the Project
        for work_cycle in WorkCycle.objects.all():
            for objective in Objective.objects.filter(project=self):
                for level in Level.objects.all():
                    l = Commitment.objects.get_or_create(
                        work_cycle=work_cycle,
                        project=self,
                        objective=objective,
                        level=level,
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
        logger.debug("Calculating level for %s", repr(self))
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
        return ProjectObjectiveCondition.objects.filter(
            project=self.project, objective=self.objective
        )

    def commitments(self):
        return Commitment.objects.filter(project=self.project, objective=self.objective)

    class Meta:
        ordering = ["project", "objective"]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "objective"], name="unique_project_objective"
            )
        ]


class ProjectObjectiveCondition(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE)
    objective = models.ForeignKey(Objective, on_delete=models.CASCADE)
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
            project=self.project, objective=self.objective
        )

    def commitments(self):
        return Commitment.objects.filter(
            project=self.project, objective=self.objective, level=self.level()
        )

    def level(self):
        return self.condition.level

    def __str__(self):
        return " > ".join((self.project.name, self.objective.name, self.condition.name))

    def name(self):
        return self.condition.name

    class Meta:
        ordering = ["project", "objective", "condition"]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "objective", "condition"],
                name="unique_project_objective_condition",
            )
        ]


class Commitment(models.Model):
    # records a commitment, to a level of an objective of a project, for a particular work cycle

    work_cycle = models.ForeignKey(WorkCycle, on_delete=models.CASCADE)
    project = models.ForeignKey("Project", on_delete=models.CASCADE)
    objective = models.ForeignKey(Objective, on_delete=models.CASCADE)
    level = models.ForeignKey(Level, on_delete=models.CASCADE)
    committed = models.BooleanField(default=False)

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
