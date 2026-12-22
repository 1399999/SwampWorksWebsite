"""Read-only project data for the passkey-protected console."""
import re
from pathlib import PurePosixPath

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.utils.http import content_disposition_header
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from landing_page import github
from landing_page.models import Project
from landing_page.views import INLINE_TYPES


def console_token(request):
    # Bind requests from an unlocked console to this login and console key.
    return salted_hmac('dashboard.console', f'{request.user.pk}:{request.session.session_key}:'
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
    used = set()
    for project in projects:
        image_names = set()
        yield {
            'name': unique_name(project.title, project.pk, used),
            'id': project.pk,
            'linked': bool(project.github_repo_id and project.files_name),
            'files': {'title': project.title, 'about': project.description,
                      'status': project.get_status_display(), 'built': project.technologies},
            'team': [[member.name, member.role] for member in project.members.all()],
            'images': [{'name': unique_name(PurePosixPath(photo.image.name).name, photo.pk, image_names),
                        'url': photo.image.url} for photo in project.images.all() if photo.image],
        }


@never_cache
@require_POST
def source(request, project_id):
    if (not request.session.get('is_admin') or not settings.CONSOLE_PASSKEY
            or not constant_time_compare(request.POST.get('token', ''), console_token(request))):
        return JsonResponse({'error': 'Open the console and enter the console passkey again.'}, status=403)
    project = Project.objects.filter(pk=project_id).first()
    if not project:
        return JsonResponse({'error': 'Project no longer exists.'}, status=404)
    repo, name = project.github_repo_id, project.files_name
    path = request.POST.get('path', '')
    if not repo or not name:
        if path:
            return JsonResponse({'error': 'File not found.'}, status=404)
        return JsonResponse({'entries': []})
    try:
        if not path:
            return JsonResponse({'entries': github.console_tree(repo, name)})
        data, _ = github.read_file(repo, name, path, allow_github=True)
        mime = INLINE_TYPES.get(PurePosixPath(path).suffix[1:].lower())
        if data.startswith(b'%PDF-'):
            mime = 'application/pdf'
        if not mime and b'\x00' not in data:
            try:
                return JsonResponse({'text': data.decode('utf-8-sig')})
            except UnicodeDecodeError:
                pass
        response = HttpResponse(data, content_type=mime or 'application/octet-stream')
        response['Content-Disposition'] = content_disposition_header(True, PurePosixPath(path).name)
        response['X-Content-Type-Options'] = 'nosniff'
        return response
    except github.RepositoryError as error:
        return JsonResponse({'error': str(error)}, status=400)
