"""Console record listings and editable root tables."""
import hashlib
import json

from django.core.exceptions import ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from swamp_works.responses import json_error
from django.http import JsonResponse

from accounts.models import User
from landing_page.models import ClubMeeting, Contact, DocumentChange, Idea, Project, ProjectImage, ProjectMember


# Editable columns first, followed by context that must stay intact.
ROOT_FILES = {
    'meeting': (ClubMeeting, ('title', 'description', 'date', 'time'), ('created_at',)),
    'users': (User, ('first_name', 'last_name', 'email'), ('username', 'role', 'is_active', 'date_joined')),
    'history': (DocumentChange, ('label', 'undone', 'expires_at'),
                ('user_id', 'document', 'model', 'object_id', 'admin_only', 'before', 'after')),
    'ideas': (Idea, ('description',), ('created_at',)),
}


def lookup_user(field, value):
    value = value.strip()
    if field not in ('username', 'email') or not value:
        raise ValidationError('Specify a username or email address.')
    query = {'username': value} if field == 'username' else {'email__iexact': value}
    matches = list(User.objects.select_for_update().filter(**query)[:2])
    if not matches:
        raise ValidationError('No matching user.')
    if len(matches) > 1:
        raise ValidationError('Multiple users match. Use a unique username.')
    return matches[0]


def root_data(model, editable, fixed, account=None):
    records = model.objects.select_for_update().order_by('pk')
    if account:
        records = records.filter(pk=account.pk)
    rows = list(records.values('id', *editable, *fixed))
    text = json.dumps(rows, cls=DjangoJSONEncoder, ensure_ascii=False, indent=2)
    return {'text': text, 'sha': hashlib.sha256(text.encode()).hexdigest(),
            'editable': ', '.join(editable)}


@transaction.atomic
def root_file(request):
    spec = ROOT_FILES.get(request.POST.get('target'))
    if not spec:
        return json_error('Unknown root file.', status=404)
    account = None
    if request.POST.get('lookup') and spec[0] is User:
        account = lookup_user(request.POST['lookup'], request.POST.get('value', ''))
    current = root_data(*spec, account)
    upload = request.FILES.get('file')
    if upload is None:
        return JsonResponse(current)
    if current['sha'] != request.POST.get('sha'):
        raise ValidationError('Records changed. Reopen the file before saving.')
    model, editable, fixed = spec
    rows = json.loads(upload.read().decode('utf-8-sig'))
    original = json.loads(current['text'])
    if not isinstance(rows, list) or len(rows) != len(original):
        raise ValidationError('Keep all existing rows.')
    for row, old in zip(rows, original):
        if not isinstance(row, dict) or row.keys() != old.keys() or any(
                json.dumps(row[k]) != json.dumps(old[k]) for k in ('id', *fixed)):
            raise ValidationError('Keep row order and read-only fields unchanged.')
        changes = {}
        for key in editable:
            value = row[key]
            if type(value) is not (bool if key == 'undone' else str) and not (key == 'time' and value is None):
                raise ValidationError(f'Invalid value for {key}.')
            if value != old[key]:
                if isinstance(value, str) and chr(0) in value:
                    raise ValidationError('Invalid text.')
                changes[key] = model._meta.get_field(key).clean(value, None)
        if changes:
            model.objects.filter(pk=old['id']).update(**changes)
    return JsonResponse(root_data(*spec, account))


def record_tables():
    projects = Project.objects.all()
    project_fields = ('id', 'title', 'status', 'is_approved', 'files_name')
    users = User.objects.all()
    user_fields = ('id', 'username', 'first_name', 'last_name', 'email', 'role', 'is_active')
    return {
        'projects': (projects, project_fields),
        'pending': (projects.filter(is_approved=False), project_fields),
        'approved': (projects.filter(is_approved=True), project_fields),
        'repositories': (projects.filter(github_repo_id__isnull=False), ('id', 'title', 'files_name')),
        'ideas': (Idea.objects.all(), ('id', 'description', 'created_at')),
        'users': (users, user_fields),
        'admins': (users.filter(role='admin'), user_fields),
        'meetings': (ClubMeeting.objects.all(), ('id', 'title', 'date', 'time', 'description')),
        'contacts': (Contact.objects.all(), ('id', 'name', 'role', 'email')),
        'teams': (ProjectMember.objects.all(), ('project__title', 'name', 'role')),
        'images': (ProjectImage.objects.all(), ('project__title', 'image')),
        'history': (DocumentChange.objects.all(), ('id', 'user__username', 'document', 'label', 'undone', 'expires_at')),
    }


def list_records(target):
    collections = record_tables()
    if target not in collections:
        return json_error('Unknown list.')
    records, fields = collections[target]
    return JsonResponse({'columns': fields, 'rows': list(records.order_by('pk').values_list(*fields))})
