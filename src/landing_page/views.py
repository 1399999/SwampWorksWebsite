import calendar
from uuid import uuid4
from datetime import date
from functools import wraps

from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.views.decorators.http import require_POST
from django.core.mail import send_mail
from django.http import Http404, HttpResponse, JsonResponse
from django.utils.http import content_disposition_header
from markdown_it import MarkdownIt
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils import timezone

from . import github
from .file_actions import file_action
from .history import calendar_url, change
from .forms import (
    ProjectForm, ProjectMemberFormSet, ProjectEditForm, EditMemberFormSet,
    IdeaForm, MeetingForm, ContactForm,
)
from .models import Project, ProjectImage, Idea, ClubMeeting, Contact


def login_required_to_post(view):
    """Anyone can view the page, but submitting its form needs a login."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if request.method == 'POST' and not request.user.is_authenticated:
            return redirect('accounts:login')
        return view(request, *args, **kwargs)
    return wrapper


def _is_pending_member(request, project):
    """Someone added to the project's team, while the project is still awaiting approval."""
    return (
        request.user.is_authenticated
        and not project.is_approved
        and project.members.filter(user=request.user).exists()
    )


def _can_manage(request, project):
    return _is_admin(request) or _is_pending_member(request, project)


def _is_admin(request):
    return request.user.is_authenticated and request.session.get('is_admin')


def _notify_admin_of_new_project(request, project):
    if not settings.ADMIN_EMAIL:
        return

    review_url = request.build_absolute_uri(reverse('dashboard:admin'))
    send_mail(
        subject='New project submitted for approval',
        message=(
            f"A new project was submitted and is waiting for approval.\n\n"
            f"Title: {project.title}\n"
            f"Description: {project.description}\n\n"
            f"Review, edit and approve it here: {review_url}"
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[settings.ADMIN_EMAIL],
        fail_silently=True,
    )


def _notify_admin_of_new_idea(request, idea):
    if not settings.ADMIN_EMAIL:
        return

    ideas_url = request.build_absolute_uri(reverse('landing_page:ideas'))
    send_mail(
        subject='New project IDEA posted',
        message=(
            f"A new project idea was posted on the Project Ideas page.\n\n"
            f"Idea: {idea.description}\n\n"
            f"View all ideas here: {ideas_url}"
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[settings.ADMIN_EMAIL],
        fail_silently=True,
    )


def index(request):

    if request.method == 'POST':
        # only a logged-in admin can add a meeting
        if not _is_admin(request):
            return redirect('landing_page:index')

        form = MeetingForm(request.POST)
        if form.is_valid():
            with change(request.user, 'calendar', form.instance, 'meeting creation'):
                form.save()
            return redirect(calendar_url(form.instance.date))
    else:
        form = MeetingForm()

    today = date.today()
    try:
        year = int(request.GET.get('year', today.year))
        month = int(request.GET.get('month', today.month))
    except ValueError:
        year, month = today.year, today.month

    if month < 1:
        month = 12
        year -= 1
    elif month > 12:
        month = 1
        year += 1

    cal = calendar.Calendar(firstweekday=6)
    month_days = cal.monthdayscalendar(year, month)

    meetings_this_month = ClubMeeting.objects.filter(date__year=year, date__month=month)
    meetings_by_day = {}
    for meeting in meetings_this_month:
        meetings_by_day.setdefault(meeting.date.day, []).append(meeting)

    weeks = []
    for week in month_days:
        week_data = []
        for day in week:
            week_data.append({
                'day': day,
                'is_today': day != 0 and date(year, month, day) == today,
                'meetings': meetings_by_day.get(day, []) if day != 0 else [],
            })
        weeks.append(week_data)

    prev_month, prev_year = (month - 1, year) if month > 1 else (12, year - 1)
    next_month, next_year = (month + 1, year) if month < 12 else (1, year + 1)

    return render(request, 'landing_page/index.html', {
        'weeks': weeks,
        'weekday_labels': ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'],
        'month_name': calendar.month_name[month],
        'year': year,
        'month': month,
        'prev_month': prev_month,
        'prev_year': prev_year,
        'next_month': next_month,
        'next_year': next_year,
        'upcoming_meetings': ClubMeeting.objects.filter(date__gte=today),
        'form': form,
        'is_admin': _is_admin(request),
    })


@require_POST
def delete_meeting(request, meeting_id):
    if not _is_admin(request):
        return redirect('landing_page:index')
    meeting = get_object_or_404(ClubMeeting, pk=meeting_id)
    url = calendar_url(meeting.date)
    with change(request.user, 'calendar', meeting, 'meeting deletion'):
        meeting.delete()
    return redirect(url)


def about(request):
    return render(request, 'landing_page/about.html')


def _save_new_images(project, files):
    for uploaded in files:
        ProjectImage.objects.create(project=project, image=uploaded)


def _files_draft(request):
    token = request.GET.get('draft') or request.POST.get('draft')
    signer = signing.Signer(salt='project-files')
    if token:
        try:
            return signer.unsign(token)
        except signing.BadSignature:
            raise Http404
    return uuid4().hex


@login_required_to_post
def projects(request):
    draft = _files_draft(request)
    token = signing.Signer(salt='project-files').sign(draft)
    submitted = False

    if request.method == 'POST':
        # logged-in members can submit a project, but it starts unapproved
        form = ProjectForm(request.POST, request.FILES)
        member_formset = ProjectMemberFormSet(request.POST, instance=Project())
        if form.is_valid() and member_formset.is_valid():
            with change(request.user, 'projects', form.instance, 'project submission', admin_only=False):
                project = form.save(commit=False)
                project.files_name = request.session.pop('files_' + draft, '')
                project.github_repo_id = request.session.pop('repo_files_' + draft, None)
                project.is_approved = False
                project.save()
                _save_new_images(project, form.cleaned_data['new_images'])
                member_formset.instance = project
                member_formset.save()
            _notify_admin_of_new_project(request, project)
            return redirect(reverse('landing_page:projects') + '?submitted=1#add-project')
    else:
        form = ProjectForm()
        member_formset = ProjectMemberFormSet(instance=Project())
        submitted = request.GET.get('submitted') == '1'

    approved = Project.objects.filter(is_approved=True).prefetch_related('images', 'members')

    # projects still awaiting approval are shown only to the people added to them
    awaiting = Project.objects.none()
    if request.user.is_authenticated:
        awaiting = (
            Project.objects.filter(is_approved=False, members__user=request.user)
            .distinct()
            .prefetch_related('images', 'members')
        )

    return render(request, 'landing_page/projects.html', {
        'awaiting_projects': awaiting,
        'ongoing_projects': approved.filter(status='ongoing'),
        'completed_projects': approved.filter(status='completed'),
        'form': form,
        'member_formset': member_formset,
        'submitted': submitted,
        'files_draft': token,
        'files_url': reverse('landing_page:new_project_files') + '?draft=' + token,
    })


def project_detail(request, project_id):
    project = get_object_or_404(
        Project.objects.prefetch_related('images', 'members'),
        pk=project_id,
    )
    #pending projects can only be viewed by admins and the people added to them
    can_edit = _can_manage(request, project)
    if not project.is_approved and not can_edit:
        raise Http404
    return render(request, 'landing_page/project_detail.html', {'project': project, 'can_edit': can_edit})


INLINE_TYPES = {
    'png': 'image/png', 'apng': 'image/apng', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg',
    'jfif': 'image/jpeg', 'gif': 'image/gif', 'webp': 'image/webp', 'avif': 'image/avif',
    'bmp': 'image/bmp', 'ico': 'image/x-icon', 'svg': 'image/svg+xml', 'pdf': 'application/pdf',
}


def _inline_file(repo_id, files_name, path, ref=''):
    mime = INLINE_TYPES.get(path.rpartition('.')[2].lower())
    if not mime or not repo_id or not github.enabled():
        raise Http404
    try:
        data, _ = github.read_file(repo_id, files_name, path, ref) if ref else github.read_file(repo_id, files_name, path)
    except github.RepositoryError as exc:
        return HttpResponse(str(exc), status=400, content_type='text/plain')
    response = HttpResponse(data, content_type=mime)
    response['Content-Disposition'] = content_disposition_header(False, path.split('/')[-1])
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    if mime == 'image/svg+xml':
        response['Content-Security-Policy'] = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:"
    return response


def project_files(request, project_id=None):
    if not request.user.is_authenticated:
        return redirect('landing_page:projects')
    if project_id is not None:
        project = get_object_or_404(Project, pk=project_id)
        if not _can_manage(request, project):
            return redirect('landing_page:projects')
        files_name = project.files_name.strip()
        repo_id = project.github_repo_id
        if not repo_id or not files_name:
            raise Http404
    else:
        if not request.GET.get('draft'):
            return redirect('landing_page:projects')
        key = 'files_' + _files_draft(request)
        files_name = request.session.get(key, '')
        repo_id = request.session.get('repo_' + key)

    if request.method == 'GET' and 'view' in request.GET:
        return _inline_file(repo_id, files_name, request.GET['view'], request.GET.get('ref', ''))
    action = request.POST.get('action')
    if request.method == 'POST' and action == 'preview-markdown':
        if not repo_id:
            raise Http404
        source = request.FILES.get('file')
        if source is None or source.size > 10 * 1024 * 1024:
            return JsonResponse({'error': 'Choose a Markdown file up to 10 MiB.'}, status=400)
        parser = MarkdownIt('commonmark', {'html': False}).enable(['table', 'strikethrough'])
        return JsonResponse({'html': parser.render(source.read().decode('utf-8', errors='replace'))})
    if request.method == 'POST' and action in ('list', 'upload', 'cancel', 'read', 'download', 'rename', 'delete',
                                             'history', 'revision', 'diff', 'restore'):
        if not github.enabled() or not repo_id or not files_name:
            return JsonResponse({'error': 'No linked GitHub repository. Reopen the project.'}, status=400)
        try:
            directory = request.POST.get('directory', '')
            path = request.POST.get('path', '')
            ref = request.POST.get('ref', '')
            if action == 'history':
                page = request.POST.get('page', '1')
                if not page.isdecimal() or len(page) > 8:
                    return JsonResponse({'error': 'Invalid history page.'}, status=400)
                return JsonResponse(github.file_history(repo_id, files_name, path, page=int(page)))
            if action == 'diff':
                return JsonResponse(github.compare_versions(repo_id, files_name, path,
                                                            request.POST.get('current_ref', ''), ref))
            if action == 'revision':
                data, version = github.read_file(repo_id, files_name, path, ref)
                try:
                    text = data.decode('utf-8') if b'\x00' not in data else None
                except UnicodeDecodeError:
                    text = None
                return JsonResponse({'text': text, 'sha': version, 'size': len(data)})
            if action == 'restore':
                return JsonResponse(github.restore_file(repo_id, files_name, path, ref, request.POST.get('sha', '')))
            if action in ('download', 'rename', 'delete'):
                return file_action(repo_id, files_name, action, request.POST.get('items', ''),
                                   request.POST.get('new_name', '').strip())
            if action == 'read':
                return JsonResponse(github.read_text_file(repo_id, files_name, request.POST.get('path', '')))
            if action == 'list':
                return JsonResponse({'files': github.sync_files(repo_id, files_name, directory=directory)})
            upload_id = request.POST.get('upload_id', '')
            if (upload_id or action == 'cancel') and not (
                    len(upload_id) == 32 and all(c in '0123456789abcdef' for c in upload_id)):
                return JsonResponse({'error': 'Invalid upload ID.'}, status=400)
            scope = f'upload:{request.user.pk}:{repo_id}:{upload_id}'
            if action == 'cancel':
                receipt = request.POST.get('receipt')
                if receipt:
                    try:
                        filename, current, previous = signing.loads(receipt, salt=scope, max_age=86400)
                    except signing.BadSignature:
                        return JsonResponse({'error': 'Invalid or expired upload receipt.'}, status=400)
                    github.cancel_saved_upload(repo_id, files_name, filename, current, previous)
                else:
                    cache.set(scope, True, timeout=600)
                return JsonResponse({'cancelled': True})
            if 'file' not in request.FILES:
                return JsonResponse({'error': 'Choose a file first.'}, status=400)
            upload = request.FILES['file']
            previous = request.POST.get('sha', '')
            result = github.sync_files(repo_id, files_name, upload, previous, directory=directory,
                                       cancel_key=scope if upload_id else None)
            if not result:
                return JsonResponse({'cancelled': True})
            if upload_id:
                path = f'{directory}/{upload.name}' if directory else upload.name
                result['receipt'] = signing.dumps([path, result['sha'], previous], salt=scope)
            return JsonResponse(result)
        except github.RepositoryError as exc:
            return JsonResponse({'error': str(exc)}, status=400)

    if not files_name:
        name = request.POST.get('files_name', '').strip()
        valid = 0 < len(name) <= 200 and '\x00' not in name
        use_github = github.enabled()
        if use_github:
            valid = valid and github.valid_name(name)
        confirmation = None
        if valid and 'revise' not in request.POST:
            confirmation = signing.Signer(salt=key).signature(f'{use_github}:{settings.GITHUB_ORG}:{name}')
            if request.POST.get('confirm') == confirmation:
                if use_github:
                    try:
                        repo_id = github.create_repository(name, key, request.user.pk)
                    except github.RepositoryError as exc:
                        return render(request, 'landing_page/project_files_name.html', {
                            'name': name, 'github_error': str(exc), 'use_github': True,
                        })
                request.session[key] = name
                request.session['repo_' + key] = repo_id
                return redirect(request.get_full_path())
        return render(request, 'landing_page/project_files_name.html', {
            'name': name, 'confirmation': confirmation,
            'use_github': use_github, 'github_org': settings.GITHUB_ORG,
            'invalid': request.method == 'POST' and not valid,
        })
    return render(request, 'landing_page/project_files.html', {
        'project_id': project_id,
        'files_name': files_name,
        'sync_enabled': bool(repo_id and github.enabled()),
        'inline_extensions': list(INLINE_TYPES),
    })


def edit_project(request, project_id):
    project = get_object_or_404(Project, pk=project_id)

    # admins, or the project's own team while it is still awaiting approval
    if not _can_manage(request, project):
        return redirect('landing_page:projects')

    back_url = reverse('landing_page:project_detail', args=[project.pk])

    if request.method == 'POST':
        form = ProjectEditForm(request.POST, request.FILES, instance=project)
        member_formset = EditMemberFormSet(request.POST, instance=project)
        if form.is_valid() and member_formset.is_valid():
            with change(request.user, f'project-{project.pk}', project, 'project edit', admin_only=False):
                form.save()
                form.cleaned_data['delete_images'].delete()
                _save_new_images(project, form.cleaned_data['new_images'])
                member_formset.save()
            return redirect(back_url)
    else:
        form = ProjectEditForm(instance=project)
        member_formset = EditMemberFormSet(instance=project)

    return render(request, 'landing_page/edit_project.html', {
        'project': project,
        'form': form,
        'member_formset': member_formset,
        'back_url': back_url,
    })


def update_project_status(request, project_id):
    project = get_object_or_404(Project, pk=project_id)

    # admins, or the project's own team while it is still awaiting approval
    if not _can_manage(request, project):
        return redirect('landing_page:projects')

    if request.method == 'POST':
        new_status = request.POST.get('status')
        if new_status in dict(Project.STATUS_CHOICES):
            with change(request.user, 'projects', project, 'project status change', admin_only=False):
                project.status = new_status
                project.save()

    return redirect('landing_page:projects')


def approve_project(request, project_id):
    if not _is_admin(request):
        return redirect('dashboard:admin')

    if request.method == 'POST':
        project = get_object_or_404(Project, pk=project_id)
        with change(request.user, 'admin', project, 'project approval'):
            project.is_approved = True
            project.admin_approved_by = request.user
            project.admin_approved_at = timezone.now()
            project.save()

    return redirect('dashboard:admin')


def reject_project(request, project_id):
    if not _is_admin(request):
        return redirect('dashboard:admin')

    if request.method == 'POST':
        project = get_object_or_404(Project, pk=project_id)
        with change(request.user, 'admin', project, 'project rejection'):
            project.delete()

    return redirect('dashboard:admin')


def delete_project(request, project_id):
    if not _is_admin(request):
        return redirect('landing_page:projects')

    if request.method == 'POST':
        project = get_object_or_404(Project, pk=project_id)
        with change(request.user, 'projects', project, 'project deletion'):
            project.delete()

    return redirect('landing_page:projects')


def delete_idea(request, idea_id):
    if not _is_admin(request):
        return redirect('landing_page:ideas')

    if request.method == 'POST':
        idea = get_object_or_404(Idea, pk=idea_id)
        with change(request.user, 'ideas', idea, 'idea deletion'):
            idea.delete()

    return redirect('landing_page:ideas')


@login_required_to_post
def ideas(request):
    if request.method == 'POST':
        form = IdeaForm(request.POST)
        if form.is_valid():
            with change(request.user, 'ideas', form.instance, 'idea submission', admin_only=False):
                idea = form.save()
            _notify_admin_of_new_idea(request, idea)
            return redirect('landing_page:ideas')
    else:
        form = IdeaForm()

    return render(request, 'landing_page/ideas.html', {
        'ideas': Idea.objects.all(),
        'form': form,
    })

def contact(request):
    if request.method == 'POST':
        # only a logged-in admin can add a contact
        if not _is_admin(request):
            return redirect('landing_page:contact')

        form = ContactForm(request.POST)
        if form.is_valid():
            with change(request.user, 'contact', form.instance, 'contact creation'):
                form.save()
            return redirect('landing_page:contact')
    else:
        form = ContactForm()

    return render(request, 'landing_page/contact.html', {
        'contacts': Contact.objects.all(),
        'form': form,
        'is_admin': _is_admin(request),
    })


def delete_contact(request, contact_id):
    if not _is_admin(request):
        return redirect('landing_page:contact')

    if request.method == 'POST':
        person = get_object_or_404(Contact, pk=contact_id)
        with change(request.user, 'contact', person, 'contact deletion'):
            person.delete()

    return redirect('landing_page:contact')


def edit_contact(request, contact_id):
    # only admins can edit a contact
    if not _is_admin(request):
        return redirect('landing_page:contact')

    person = get_object_or_404(Contact, pk=contact_id)

    if request.method == 'POST':
        form = ContactForm(request.POST, instance=person)
        if form.is_valid():
            with change(request.user, 'contact', form.instance, 'contact edit'):
                form.save()
            return redirect('landing_page:contact')
    else:
        form = ContactForm(instance=person)

    return render(request, 'landing_page/edit_contact.html', {'form': form, 'person': person})

#Add other views here
