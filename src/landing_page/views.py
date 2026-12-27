import calendar
from uuid import uuid4
from datetime import date
from functools import wraps

from django.conf import settings
from django.core import signing
from django.views.decorators.http import require_POST
from django.core.mail import send_mail
from django.http import Http404
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils import timezone

from accounts.permissions import admin_required, can_manage_project, is_admin
from . import github
from .file_requests import handle_file_post, inline_file
from .file_limits import MAX_FILE_BYTES
from .file_service import INLINE_TYPES, RepositoryFiles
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
        if not is_admin(request):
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
        'is_admin': is_admin(request),
    })


@require_POST
@admin_required('landing_page:index')
def delete_meeting(request, meeting_id):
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
    member_project_ids = set()
    if request.user.is_authenticated:
        member_project_ids = set(request.user.project_memberships.values_list('project_id', flat=True))
        awaiting = (
            Project.objects.filter(is_approved=False, members__user=request.user)
            .distinct()
            .prefetch_related('images', 'members')
        )

    return render(request, 'landing_page/projects.html', {
        'awaiting_projects': awaiting,
        'member_project_ids': member_project_ids,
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
    can_edit = can_manage_project(request, project)
    if not project.is_approved and not can_edit:
        raise Http404
    return render(request, 'landing_page/project_detail.html', {'project': project, 'can_edit': can_edit})


def project_files(request, project_id=None):
    if not request.user.is_authenticated:
        return redirect('landing_page:projects')
    if project_id is not None:
        project = get_object_or_404(Project, pk=project_id)
        if not can_manage_project(request, project):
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

    files = RepositoryFiles(repo_id, files_name)
    if request.method == 'GET' and 'view' in request.GET:
        return inline_file(files, request.GET['view'], request.GET.get('ref', ''))
    if request.method == 'POST':
        response = handle_file_post(request, files)
        if response is not None:
            return response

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
        'max_file_bytes': MAX_FILE_BYTES, 'inline_extensions': list(INLINE_TYPES),
    })


def edit_project(request, project_id):
    project = get_object_or_404(Project, pk=project_id)

    if not can_manage_project(request, project):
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

    if not can_manage_project(request, project):
        return redirect('landing_page:projects')

    if request.method == 'POST':
        new_status = request.POST.get('status')
        if new_status in dict(Project.STATUS_CHOICES):
            with change(request.user, 'projects', project, 'project status change', admin_only=False):
                project.status = new_status
                project.save()

    return redirect('landing_page:projects')


@admin_required('dashboard:admin')
def approve_project(request, project_id):
    if request.method == 'POST':
        project = get_object_or_404(Project, pk=project_id)
        with change(request.user, 'admin', project, 'project approval'):
            project.is_approved = True
            project.admin_approved_by = request.user
            project.admin_approved_at = timezone.now()
            project.save()

    return redirect('dashboard:admin')


@admin_required('dashboard:admin')
def reject_project(request, project_id):
    if request.method == 'POST':
        project = get_object_or_404(Project, pk=project_id)
        with change(request.user, 'admin', project, 'project rejection'):
            project.delete()

    return redirect('dashboard:admin')


@admin_required('landing_page:projects')
def delete_project(request, project_id):
    if request.method == 'POST':
        project = get_object_or_404(Project, pk=project_id)
        with change(request.user, 'projects', project, 'project deletion'):
            project.delete()

    return redirect('landing_page:projects')


@admin_required('landing_page:ideas')
def delete_idea(request, idea_id):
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
        if not is_admin(request):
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
        'is_admin': is_admin(request),
    })


@admin_required('landing_page:contact')
def delete_contact(request, contact_id):
    if request.method == 'POST':
        person = get_object_or_404(Contact, pk=contact_id)
        with change(request.user, 'contact', person, 'contact deletion'):
            person.delete()

    return redirect('landing_page:contact')


@admin_required('landing_page:contact')
def edit_contact(request, contact_id):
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
