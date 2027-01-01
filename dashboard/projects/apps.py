from django.apps import AppConfig


class ProjectsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "projects"

    def ready(self):
        from django.db.models.signals import post_delete
        from framework.models import Condition
        from .models import prune_orphan_commitments, recalculate_projectobjectives

        def on_condition_deleted(sender, instance, **kwargs):
            recalculate_projectobjectives([instance.objective_id])
            prune_orphan_commitments(instance.objective_id, instance.level_id)

        post_delete.connect(
            on_condition_deleted,
            sender=Condition,
            dispatch_uid="projects.reconcile_on_condition_delete",
        )
