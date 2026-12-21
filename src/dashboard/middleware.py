from django.core.cache import cache
from django.http import JsonResponse

RUN_LOCK = 'admin-checks-running'
FILE_PAGES = {'landing_page:project_files', 'landing_page:new_project_files'}


class TestRunMiddleware:
    """Allow the tester to navigate, monitor progress and cancel during a run."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view, args, kwargs):
        if not request.user.is_authenticated:
            return None
        run = cache.get(RUN_LOCK)
        if not run or run['user'] != request.user.pk:
            return None
        request.active_test = run
        name = request.resolver_match.view_name
        if name == 'dashboard:run_checks' and request.POST.get('action') in ('progress', 'cancel'):
            return None
        if name in FILE_PAGES:
            # Opening a folder fetches its entries using a POST request.
            if request.method == 'POST' and request.POST.get('action') == 'list':
                return None
        if request.method in ('GET', 'HEAD', 'OPTIONS'):
            if name != 'accounts:logout' and not (name in FILE_PAGES and 'view' in request.GET):
                return None
        return JsonResponse({'error': 'Only navigation is available while tests run.'}, status=423)
