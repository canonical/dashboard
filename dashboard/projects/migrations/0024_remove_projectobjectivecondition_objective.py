from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("projects", "0023_remove_commitment_committed"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="projectobjectivecondition",
            options={"ordering": ["project", "condition"]},
        ),
        migrations.RemoveConstraint(
            model_name="projectobjectivecondition",
            name="unique_project_objective_condition",
        ),
        migrations.RemoveField(
            model_name="projectobjectivecondition",
            name="objective",
        ),
        migrations.AddConstraint(
            model_name="projectobjectivecondition",
            constraint=models.UniqueConstraint(
                fields=("project", "condition"),
                name="unique_project_condition",
            ),
        ),
    ]
