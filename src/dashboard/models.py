from django.db import models


class TestReport(models.Model):
    section = models.CharField(max_length=32, primary_key=True)
    finished = models.DateTimeField()
    results = models.JSONField()
