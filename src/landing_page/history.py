"""Chronological history per actor, optionally scoped to a document."""
from contextlib import contextmanager
from swamp_works.constants import HISTORY_LIFETIME

from django.db import transaction
from django.db.models import FileField
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import User

from .models import (
    ClubMeeting, Contact, DocumentChange, Idea, Project, ProjectImage, ProjectMember,
)

MODELS = {model._meta.model_name: model for model in (ClubMeeting, Contact, Idea, Project, User)}
PAGES = {
    'calendar': 'landing_page:index',
    'ideas': 'landing_page:ideas',
    'contact': 'landing_page:contact',
    'projects': 'landing_page:projects',
    'admin': 'dashboard:admin',
}


def current_document(match):
    if not match:
        return None
    if match.view_name in ('landing_page:project_detail', 'landing_page:edit_project'):
        return f"project-{match.kwargs['project_id']}"
    if match.view_name in ('landing_page:index', 'landing_page:about'):
        return 'calendar'
    if match.view_name == 'landing_page:edit_contact':
        return f"contact-{match.kwargs['contact_id']}"
    return next((key for key, view in PAGES.items() if view == match.view_name), None)


def destination(document, state):
    if document.startswith('project-'):
        return reverse('landing_page:project_detail', args=[document.split('-')[1]])
    if document.startswith('contact-'):
        return reverse(PAGES['contact'])
    url = reverse(PAGES[document])
    if document == 'calendar':
        return calendar_url(state['record']['date'])
    return url


def calendar_url(date):
    year, month, _ = str(date).split('-')
    return f"{reverse(PAGES['calendar'])}?year={year}&month={month}#calendar-section"


def fields(obj):
    # Keep full precision for timestamps and save file references, not file contents.
    result = {}
    for field in obj._meta.concrete_fields:
        value = getattr(obj, field.attname)
        if hasattr(value, 'isoformat'):
            value = value.isoformat()
        elif isinstance(field, FileField):
            value = str(value)
        result[field.attname] = value
    return result


def snapshot(model, pk):
    obj = model.objects.filter(pk=pk).first()
    if obj is None:
        return None
    if model is User:
        if obj.delete_after:
            return None
        return {'role': obj.role, 'active': obj.is_active}
    state = {'record': fields(obj)}
    if model is Project:
        # Project snapshots must retain hidden memberships until account deletion expires.
        members = ProjectMember.all_members.filter(project_id=pk).order_by('pk')
        state['members'] = [fields(member) for member in members]
        state['images'] = [fields(image) for image in obj.images.order_by('pk')]
    return state


@contextmanager
def change(actor, document, obj, label, *, admin_only=True):
    """Group a form and its related writes into a single history entry."""
    with transaction.atomic():
        model, pk = type(obj), obj.pk
        before = snapshot(model, pk) if pk else None
        yield
        pk = pk or obj.pk
        after = snapshot(model, pk)
        if before == after:
            return
        history = DocumentChange.objects.filter(user=actor, document=document)
        history.filter(undone=True).delete()
        DocumentChange.objects.create(
            user=actor, document=document, model=model._meta.model_name,
            object_id=pk, before=before, after=after, label=label,
            admin_only=admin_only, expires_at=timezone.now() + HISTORY_LIFETIME,
        )


def available(actor, document, action):
    if not document or not actor.is_authenticated or not actor.is_active:
        return None
    redo = action == 'redo'
    contact_id = None
    if document.startswith('contact-'):
        contact_id = document.removeprefix('contact-')
        if not contact_id.isdecimal() or len(contact_id) > 18:
            return None
        document = 'contact'
    entries = DocumentChange.objects.filter(
        user=actor, undone=redo, expires_at__gt=timezone.now(),
    )
    if document != 'all':
        entries = entries.filter(document=document)
    if contact_id:
        entries = entries.filter(object_id=contact_id)
    if actor.role != 'admin':
        entries = entries.filter(admin_only=False)
    seen = set()
    for entry in entries.order_by('pk' if redo else '-pk').iterator(chunk_size=10):
        key = (entry.model, entry.object_id)
        if key in seen:
            continue
        seen.add(key)
        expected = entry.before if redo else entry.after
        model = MODELS[entry.model]
        if model is User:
            if entry.object_id == actor.pk:
                continue
            if expected is None and not User.objects.filter(
                pk=entry.object_id, delete_after__gt=timezone.now(),
            ).exists():
                continue
        target = entry.after if redo else entry.before
        if model is Project and target:
            ids = {member['user_id'] for member in target['members']}
            ids.add(target['record']['admin_approved_by_id'])
            ids.discard(None)
            if ids and User.objects.filter(pk__in=ids).count() != len(ids):
                continue
        if snapshot(model, entry.object_id) != expected:
            # Never overwrite someone else's subsequent edit.
            continue
        if model is Project and entry.before and entry.after and actor.role != 'admin':
            if not any(
                member['user_id'] == actor.pk for member in expected['members']
            ):
                continue
        return entry
    return None


def save_record(model, data, inserting):
    values = {
        f.attname: f.to_python(data[f.attname]) for f in model._meta.concrete_fields
    }
    # As with fixture loading, preserve auto_now_add values on restoration.
    model(**values).save_base(raw=True, force_insert=inserting, force_update=not inserting)


def restore(model, pk, target, inserting):
    if target is None:
        model.objects.filter(pk=pk).delete()
        return
    save_record(model, target['record'], inserting)
    if model is Project:
        for child, key in ((ProjectMember, 'members'), (ProjectImage, 'images')):
            child._base_manager.filter(project_id=pk).delete()
            for data in target[key]:
                save_record(child, data, True)


def delete_record(actor, document, obj, label):
    with change(actor, document, obj, label):
        obj.delete()


def save_form(actor, document, form, label, *, admin_only=True):
    with change(actor, document, form.instance, label, admin_only=admin_only):
        return form.save()


def mark_applied(entry):
    entry.undone = not entry.undone
    entry.save(update_fields=['undone'])


@transaction.atomic
def apply_history(request, document, action, entry_id=None):
    """Return the selected change and any pending admin confirmation response.

    Web forms must match the displayed entry. Console commands select the latest.
    """
    DocumentChange.purge_expired()
    if action not in ('undo', 'redo'):
        return None, None
    entry = available(request.user, document, action)
    if not entry or (entry_id is not None and entry.pk != entry_id):
        return None, None
    undo = action == 'undo'
    target = entry.before if undo else entry.after
    previous = entry.after if undo else entry.before
    if entry.model == 'user':
        account = User.objects.get(pk=entry.object_id)
        if target is None:
            account.archive(entry.expires_at)
        elif previous is None:
            account.delete_after = None
            account.is_active = target['active']
            account.save(update_fields=['delete_after', 'is_active'])
        elif target['role'] == 'admin':
            # A role grant still needs the usual email confirmation.
            from dashboard.views import send_admin_confirmation
            return entry, send_admin_confirmation(request, account, entry.pk)
        else:
            account.role = 'user'
            account.save(update_fields=['role'])
    else:
        restore(MODELS[entry.model], entry.object_id, target, previous is None)
    mark_applied(entry)
    return entry, None


@require_POST
def apply_change(request, document, action, entry_id):
    entry, confirmation = apply_history(request, document, action, entry_id)
    if confirmation is not None:
        return confirmation
    if not entry:
        return redirect('landing_page:index')
    target = entry.before if entry.undone else entry.after
    state = target or entry.before or entry.after
    if document == 'all':
        marker = f'{entry.model}-{entry.object_id}'
        if entry.document == 'calendar':
            marker = f"day-{int(state['record']['date'][-2:])}"
        elif entry.document == 'projects' and not target:
            marker = state['record']['status']
        request.session['history_highlight'] = [entry.document, marker]
    return redirect(destination(entry.document, state))
