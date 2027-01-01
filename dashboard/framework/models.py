from django.db import models


class AgreementStatus(models.Model):
    name = models.CharField(max_length=200, unique=True)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name_plural = "Project agreement statuses"


class ProjectStatus(models.Model):
    name = models.CharField(max_length=200, unique=True)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "Project review status"
        verbose_name_plural = "Project review statuses"


class Level(models.Model):
    name = models.CharField(max_length=200, unique=True)
    value = models.SmallIntegerField()

    def __str__(self):
        return self.name

    class Meta:
        ordering = ["value"]
        verbose_name = "Maturity level"


class Reason(models.Model):
    name = models.CharField(max_length=200, unique=True)
    value = models.SmallIntegerField()

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "Objective unstarted reason"
        ordering = ["value"]


class WorkCycle(models.Model):
    name = models.CharField(max_length=200, unique=True)
    timestamp = models.DateField("Ends")
    is_current = models.BooleanField("Is the current cycle", default=False)

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        is_new = self._state.adding
        super().save(*args, **kwargs)
        if not is_new:
            return

        from projects.models import Project, QI  # avoids circular import

        project_ids = list(Project.objects.values_list("id", flat=True))
        if project_ids:
            QI.objects.bulk_create(
                [QI(workcycle=self, project_id=project_id) for project_id in project_ids],
                ignore_conflicts=True,
            )

    @classmethod
    def name_of_current(cls):
        """Returns a comma-separated list of names, in case multiple cycles are marked as current."""
        work_cycles = cls.objects.filter(is_current=True)
        return ", ".join([work_cycle.name for work_cycle in work_cycles])

    class Meta:
        verbose_name = "Cycle"
        ordering = ["timestamp"]


class ObjectiveGroup(models.Model):
    name = models.CharField(max_length=100, unique=True)

    def __str__(self):
        return self.name

    class Meta:
        ordering = ["id"]


class Objective(models.Model):
    # a dimension in which quality can be measured

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(null=True, blank=True)
    group = models.ForeignKey(
        "ObjectiveGroup", null=True, blank=True, on_delete=models.SET_NULL
    )
    weight = models.SmallIntegerField()

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        is_new = self._state.adding
        super().save(*args, **kwargs)
        if not is_new:
            return

        from projects.models import Project, ProjectObjective  # avoids circular import

        project_ids = list(Project.objects.values_list("id", flat=True))
        if project_ids:
            ProjectObjective.objects.bulk_create(
                [
                    ProjectObjective(project_id=project_id, objective=self)
                    for project_id in project_ids
                ],
                ignore_conflicts=True,
            )

    class Meta:
        ordering = ["group", "name"]


class Condition(models.Model):

    # e.g. "All new content is created according to Diátaxis principles"
    name = models.TextField(max_length=400)
    objective = models.ForeignKey(Objective, on_delete=models.CASCADE)
    level = models.ForeignKey(Level, on_delete=models.CASCADE)

    def __str__(self):
        from django.utils.html import strip_tags
        return strip_tags(self.name)

    def save(self, *args, **kwargs):
        from projects.models import (
            ProjectObjective,
            ProjectObjectiveCondition,
            prune_orphan_commitments,
            recalculate_projectobjectives,
        )  # avoids circular import

        is_new = self._state.adding
        old = (
            None
            if is_new
            else Condition.objects.filter(pk=self.pk)
            .values_list("objective_id", "level_id")
            .first()
        )

        super().save(*args, **kwargs)

        if is_new:
            project_ids = list(
                ProjectObjective.objects.filter(objective_id=self.objective_id).values_list(
                    "project_id", flat=True
                )
            )
            if project_ids:
                ProjectObjectiveCondition.objects.bulk_create(
                    [
                        ProjectObjectiveCondition(project_id=project_id, condition=self)
                        for project_id in project_ids
                    ],
                    ignore_conflicts=True,
                )
            recalculate_projectobjectives([self.objective_id])
        elif old is not None and old != (self.objective_id, self.level_id):
            old_objective_id, old_level_id = old
            recalculate_projectobjectives({old_objective_id, self.objective_id})
            prune_orphan_commitments(old_objective_id, old_level_id)

    class Meta:
        ordering = ["objective__name", "level__value"]
