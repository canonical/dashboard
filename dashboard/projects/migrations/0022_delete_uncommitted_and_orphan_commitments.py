from django.db import migrations


BATCH_SIZE = 500


def delete_uncommitted_and_orphan_commitments(apps, schema_editor):
    Commitment = apps.get_model("projects", "Commitment")
    Condition = apps.get_model("framework", "Condition")

    valid_pairs = set(Condition.objects.values_list("objective_id", "level_id"))

    to_delete = []
    for cid, committed, objective_id, level_id in Commitment.objects.values_list(
        "id", "committed", "objective_id", "level_id"
    ):
        if not committed or (objective_id, level_id) not in valid_pairs:
            to_delete.append(cid)

    for i in range(0, len(to_delete), BATCH_SIZE):
        Commitment.objects.filter(id__in=to_delete[i : i + BATCH_SIZE]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("framework", "0014_alter_agreementstatus_name_alter_level_name_and_more"),
        ("projects", "0021_project_updated_at_project_updated_by"),
    ]

    operations = [
        migrations.RunPython(
            delete_uncommitted_and_orphan_commitments,
            migrations.RunPython.noop,
        ),
    ]
