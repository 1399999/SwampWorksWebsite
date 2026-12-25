from django.conf import settings
from django.db import models
from django.utils import timezone


class Project(models.Model):
    STATUS_CHOICES = [
        ('ongoing', 'Ongoing'),
        ('completed', 'Completed'),
    ]

    title = models.CharField(max_length=200, default='')
    files_name = models.CharField(max_length=200, blank=True, default='', editable=False)
    github_repo_id = models.PositiveBigIntegerField(null=True, editable=False, unique=True)
    description = models.TextField()
    technologies = models.CharField(
        max_length=300,
        blank=True,
        help_text='Comma-separated, e.g. Python, Pygame, Arduino',
    )
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='ongoing')
    #is_approved means the project is published, only admins can set it
    is_approved = models.BooleanField(default=False)
    admin_approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='+',
    )
    admin_approved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.title or self.description[:50]

    @property
    def technology_list(self):
        return [tech.strip() for tech in self.technologies.split(',') if tech.strip()]


class ProjectImage(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='images')
    image = models.ImageField(upload_to='projects/')

    class Meta:
        ordering = ['id']

    def __str__(self):
        return f"Photo for {self.project}"


class VisibleProjectMembers(models.Manager):
    def get_queryset(self):
        # Keep legacy text-only members, but hide archived accounts during the undo window.
        return super().get_queryset().filter(user__delete_after__isnull=True)


class ProjectMember(models.Model):
    objects = VisibleProjectMembers()
    all_members = models.Manager()
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='members')
    name = models.CharField(max_length=100)
    role = models.CharField(max_length=100)
    # set when the person was picked from the user dropdown; this is what grants access
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.CASCADE, related_name='project_memberships',
    )

    class Meta:
        ordering = ['id']

    def __str__(self):
        return f"{self.name} ({self.role})"


class Idea(models.Model):
    description = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.description[:50]


class ClubMeeting(models.Model):
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    date = models.DateField()
    time = models.TimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['date', 'time']

    def __str__(self):
        return f"{self.title} ({self.date})"


class Contact(models.Model):
    name = models.CharField(max_length=100)
    role = models.CharField(max_length=100)
    email = models.EmailField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f"{self.name} ({self.role})"


class DocumentChange(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    document = models.CharField(max_length=100)
    model = models.CharField(max_length=40)
    object_id = models.PositiveBigIntegerField()
    label = models.CharField(max_length=100)
    before = models.JSONField(null=True)
    after = models.JSONField(null=True)
    undone = models.BooleanField(default=False)
    admin_only = models.BooleanField(default=True)
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        indexes = [models.Index(fields=['user', 'document', 'undone', 'id'])]

    @classmethod
    def purge_expired(cls):
        from accounts.models import User

        archived = User.objects.filter(delete_after__lte=timezone.now())
        if archived.exists():
            archived.delete()
        expired = cls.objects.filter(expires_at__lte=timezone.now())
        if expired.exists():
            expired.delete()
