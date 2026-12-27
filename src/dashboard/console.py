"""Project files for the passkey-protected console."""
import csv
import io
import json
import re
import subprocess
import uuid
from pathlib import PurePosixPath

from PIL import Image

from accounts.permissions import is_admin
from django.conf import settings
from django import forms
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse
from swamp_works.responses import json_error
from django.http import HttpResponse, JsonResponse
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from landing_page import github, history
from landing_page.forms import MEMBER_ROLE_CHOICES, user_name_choices
from accounts.models import User
from landing_page.models import Project, ProjectMember, ProjectImage
from landing_page.file_service import INLINE_TYPES, RepositoryFiles, file_response
from landing_page.file_limits import MAX_FILE_BYTES, SIZE_ERROR
from . import console_git
from .console_tables import ROOT_FILES, list_records, lookup_user, root_file


@transaction.atomic
def assign_member(project, data):
    project = Project.objects.select_for_update().get(pk=project.pk)
    members = list(project.members.order_by('pk'))
    if json.loads(data.get('original', 'null')) != [[m.name, m.role] for m in members]:
        raise ValidationError('Team changed. Reload the console before editing.')
    index = int(data.get('row', '-1'))
    if not 0 <= index < len(members):
        raise ValidationError('Invalid team row.')
    account = lookup_user(data.get('lookup'), data.get('value', ''))
    member = members[index]
    if not account.is_active or account.delete_after or any(
            m.user_id == account.pk and m.pk != member.pk for m in members):
        raise ValidationError('Account is inactive or already on this team.')
    member.user = account
    member.name = account.get_full_name() or account.username
    member.full_clean()
    member.save(update_fields=['user', 'name'])
    return JsonResponse({'team': [[m.name, m.role] for m in members]})


def console_token(request):
    # Bind requests from an unlocked console to this login and console key.
    return salted_hmac('dashboard.console.email-verified', f'{request.user.pk}:{request.session.session_key}:'
                       f'{settings.CONSOLE_PASSKEY}', algorithm='sha256').hexdigest()


def unique_name(raw, pk, used):
    name = re.sub(r'[/\\\x00-\x1f]', '_', raw).strip()
    if name in ('', '.', '..', '~', '-'):
        name = f'project-{pk}'
    while name in used:
        name += f' ({pk})'
    used.add(name)
    return name


def project_directories():
    projects = Project.objects.prefetch_related('images', 'members').order_by('title', 'pk')
    used = set(ROOT_FILES)
    for project in projects:
        image_names = set()
        yield {
            'name': unique_name(project.title, project.pk, used),
            'id': project.pk,
            'detail': reverse('landing_page:project_detail', args=[project.pk]),
            'edit': reverse('landing_page:edit_project', args=[project.pk]),
            'filesUrl': reverse('landing_page:project_files', args=[project.pk]),
            'approved': project.is_approved,
            'linked': bool(project.github_repo_id and project.files_name),
            'files': {'title': project.title, 'about': project.description,
                      'status': project.get_status_display(), 'built': project.technologies},
            'team': [[member.name, member.role] for member in project.members.all()],
            'images': [{'id': photo.pk, 'name': unique_name(PurePosixPath(photo.image.name).name, photo.pk, image_names),
                        'url': photo.image.url} for photo in project.images.all() if photo.image],
        }


def save_team(project, text, original):
    members = list(project.members.order_by('pk'))
    if original != [[m.name, m.role] for m in members]:
        raise ValidationError('Team changed. Reload the console before editing.')
    rows = csv.reader(io.StringIO(text, newline=''), strict=True)
    if next(rows, None) != ['Name', 'Role']:
        raise ValidationError('Keep the Name,Role header.')
    accounts = {label: int(pk) for pk, label in user_name_choices() if pk}
    result, seen = [], set()
    for row in rows:
        if not row:
            continue
        if len(row) != 2 or not row[0].strip():
            raise ValidationError(f'Expected Name,Role on row {rows.line_num}.')
        name, role = (value.strip() for value in row)
        # Preserve account links for existing names, including legacy unlinked members.
        old = next((m for m in members if m.name == name), None)
        if old:
            members.remove(old)
            user_id = old.user_id
        elif name in accounts:
            user_id = accounts[name]
        else:
            raise ValidationError(f'Unknown or ambiguous account: {name}. Use the project member dropdown label.')
        if role not in dict(MEMBER_ROLE_CHOICES) and not (old and old.role == role):
            raise ValidationError('Role must be Member or Leader.')
        key = user_id or name
        if key in seen:
            raise ValidationError('Duplicate team member.')
        seen.add(key)
        member = project.members.model(project=project, name=name, role=role, user_id=user_id)
        member.full_clean(exclude=['user'])
        result.append(member)
    if sum(m.role == 'Leader' for m in result) > 1:
        raise ValidationError('Only one leader is allowed.')
    project.members.all().delete()
    project.members.bulk_create(result)
    return {'team': [[m.name, m.role] for m in result]}


@transaction.atomic
def save_local(project, target, upload, original):
    project = Project.objects.select_for_update().get(pk=project.pk)
    if target.startswith('image:'):
        photo = project.images.filter(pk=target[6:]).first() if target[6:].isdigit() else None
        if not photo:
            raise ValidationError('Image not found.')
        name = PurePosixPath(photo.image.name).name
        upload.name = name
        image = forms.ImageField().clean(upload)
        if image.image.format != Image.registered_extensions().get(PurePosixPath(name).suffix.lower()):
            raise ValidationError('Use the original image format.')
        # Keep the basename while giving the replacement a fresh storage/cache key.
        photo.image.save(f'{uuid.uuid4().hex[:12]}/{name}', image)
        return {'image': photo.image.url}
    text = upload.read().decode('utf-8-sig')
    if '\x00' in text:
        raise ValidationError('Expected UTF-8 text.')
    if target == 'team':
        return save_team(project, text, json.loads(original))
    field = {'title':'title', 'about':'description', 'built':'technologies', 'status':'status'}.get(target)
    if not field:
        raise ValidationError('Unknown project file.')
    current = project.get_status_display() if field == 'status' else getattr(project, field)
    if current != json.loads(original):
        raise ValidationError('File changed. Reload the console before editing.')
    if field != 'description':
        text = text.strip()
    if field == 'status':
        text = text.lower()
    value = project._meta.get_field(field).clean(text, project)
    setattr(project, field, value)
    project.save(update_fields=[field])
    return {'text': project.get_status_display() if field == 'status' else value}


@transaction.atomic
def console_change(request):
    action = request.POST['action']
    document = request.POST.get('document', 'all')
    if action not in ('undo', 'redo') or not (
        document in history.PAGES or document == 'all' or re.fullmatch(r'project-[0-9]+', document)
    ):
        return json_error('Invalid history command or page.')
    entry, confirmation = history.apply_history(request, document, action)
    if not entry:
        return JsonResponse({'message': f'Nothing to {action}.'})
    if confirmation is not None:
        return JsonResponse({'message': 'Change not applied. Check for a required admin email confirmation.'})
    result = {'message': f'{"Undid" if entry.undone else "Redid"} {entry.label}.'}
    if entry.model == 'project':
        result['projects'] = list(project_directories())
    return JsonResponse(result)


@transaction.atomic
def reject_pending(request, project_id):
    project = Project.objects.select_for_update().filter(pk=project_id, is_approved=False).first()
    if not project:
        return json_error('Project is no longer pending.', status=409)
    history.delete_record(request.user, 'admin', project, 'project rejection')
    return JsonResponse({'projects': list(project_directories())})


@never_cache
@require_POST
def source(request, project_id):
    if (not is_admin(request) or not settings.CONSOLE_PASSKEY
            or not constant_time_compare(request.POST.get('token', ''), console_token(request))):
        return json_error('Open the console and enter the console passkey again.', status=403)
    if project_id and request.POST.get('action') == 'reject':
        return reject_pending(request, project_id)
    if project_id == 0:
        if request.POST.get('action') == 'list':
            return list_records(request.POST.get('target'))
        if request.POST.get("action"):
            return console_change(request)
        try:
            return root_file(request)
        except ValidationError as error:
            return json_error(' '.join(error.messages))
        except (ValueError, IntegrityError, OverflowError, RecursionError):
            return json_error('Invalid JSON or field value.')
    project = Project.objects.filter(pk=project_id).first()
    if not project:
        return json_error('Project no longer exists.', status=404)
    repo, name = project.github_repo_id, project.files_name
    files = RepositoryFiles(repo, name)
    if request.POST.get('action') == 'assign_member':
        try:
            return assign_member(project, request.POST)
        except (ValidationError, ValueError) as error:
            message = ' '.join(error.messages) if isinstance(error, ValidationError) else 'Invalid team data.'
            return json_error(message)
    path = request.POST.get('path', '')
    target = request.POST.get('target', '')
    upload = request.FILES.get('file')
    local = console_git.workspace(request.user, repo) if repo else None
    working = local and local.is_dir() and (target == 'src' or not target)
    try:
        if request.POST.get('action') == 'git':
            return JsonResponse(console_git.execute(request, project))
        if working:
            with console_git.locked(local):
                if not path:
                    return JsonResponse({'entries': console_git.tree(local), 'working': True})
                data, sha = console_git.file_contents(local, path, upload, request.POST.get('sha'))
                if upload is not None:
                    return JsonResponse({'sha': sha, 'working': True})
    except (github.RepositoryError, ValueError) as error:
        return json_error(str(error))
    except (OSError, subprocess.TimeoutExpired):
        return json_error('Git unavailable, timed out or could not access the working copy.', status=503)
    if upload is not None:
        if upload.size > MAX_FILE_BYTES:
            return json_error(SIZE_ERROR)
        try:
            if target == 'src':
                return JsonResponse(files.replace(path, upload, request.POST.get('sha')))
            return JsonResponse(save_local(project, target, upload, request.POST.get('original', 'null')))
        except ValidationError as error:
            return json_error(' '.join(error.messages))
        except (github.RepositoryError, csv.Error, ValueError) as error:
            return json_error(str(error))
    if target.startswith('image:'):
        photo = project.images.filter(pk=target[6:]).first() if target[6:].isdigit() else None
        if not photo:
            return json_error('Image not found.', status=404)
        with photo.image.open('rb') as image:
            return HttpResponse(image.read(), content_type='application/octet-stream')
    if not repo or not name:
        if path:
            return json_error('File not found.', status=404)
        return JsonResponse({'entries': []})
    try:
        if not path:
            return JsonResponse({'entries': files.entries(recursive=True)})
        if not working:
            data, sha = files.read(path, allow_github=True)
        if request.POST.get('raw'):
            return HttpResponse(data, content_type='application/octet-stream', headers={'X-File-Sha': sha})
        mime = INLINE_TYPES.get(PurePosixPath(path).suffix[1:].lower())
        if data.startswith(b'%PDF-'):
            mime = 'application/pdf'
        if not mime and b'\x00' not in data:
            try:
                return JsonResponse({'text': data.decode('utf-8-sig')})
            except UnicodeDecodeError:
                pass
        return file_response(path, data, mime or 'application/octet-stream', attachment=True)
    except github.RepositoryError as error:
        return json_error(str(error))
