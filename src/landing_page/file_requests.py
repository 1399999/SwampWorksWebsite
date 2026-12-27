"""HTTP-only file operations, including draft uploads and cancellation receipts."""
from django.core import signing
from django.core.cache import cache
from django.http import Http404, HttpResponse, JsonResponse
from markdown_it import MarkdownIt

from . import github
from .file_actions import file_action
from .file_limits import MAX_FILE_BYTES, MAX_FILE_MIB
from .file_service import INLINE_TYPES, file_response


def inline_file(files, path, ref=''):
    mime = INLINE_TYPES.get(path.rpartition('.')[2].lower())
    if not mime or not files.repo_id or not github.enabled():
        raise Http404
    try:
        data, _ = files.read(path, ref)
    except github.RepositoryError as exc:
        return HttpResponse(str(exc), status=400, content_type='text/plain')
    return file_response(path, data, mime, attachment=False)


def handle_file_post(request, files):
    repo_id, files_name = files.repo_id, files.name
    action = request.POST.get('action')
    if action == 'preview-markdown':
        if not repo_id:
            raise Http404
        source = request.FILES.get('file')
        if source is None or source.size > MAX_FILE_BYTES:
            return JsonResponse({'error': f'Choose a Markdown file up to {MAX_FILE_MIB} MiB.'}, status=400)
        parser = MarkdownIt('commonmark', {'html': False}).enable(['table', 'strikethrough'])
        return JsonResponse({'html': parser.render(source.read().decode('utf-8', errors='replace'))})
    if action in ('list', 'upload', 'cancel', 'read', 'download', 'rename', 'delete',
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
                data, version = files.read(path, ref)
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
                return JsonResponse({'files': files.entries(directory)})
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
            result = files.save(upload, previous, directory=directory, cancel_key=scope if upload_id else None)
            if not result:
                return JsonResponse({'cancelled': True})
            if upload_id:
                path = f'{directory}/{upload.name}' if directory else upload.name
                result['receipt'] = signing.dumps([path, result['sha'], previous], salt=scope)
            return JsonResponse(result)
        except (github.RepositoryError, ValueError) as exc:
            return JsonResponse({'error': str(exc)}, status=400)
    return None  # The project naming form has no file action.
