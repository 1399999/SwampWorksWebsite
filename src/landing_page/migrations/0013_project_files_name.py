from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('landing_page', '0012_documentchange_delete_meetingdeletion_and_more')]
    operations = [
        migrations.AddField(
            model_name='project',
            name='files_name',
            field=models.CharField(max_length=200, blank=True, default='', editable=False),
        ),
    ]
