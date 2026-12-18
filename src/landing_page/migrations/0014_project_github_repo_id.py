from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('landing_page', '0013_project_files_name')]
    operations = [
        migrations.AddField(
            model_name='project',
            name='github_repo_id',
            field=models.PositiveBigIntegerField(null=True, editable=False, unique=True),
        ),
    ]
