from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("projects", "0022_delete_uncommitted_and_orphan_commitments"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="commitment",
            name="committed",
        ),
    ]
