"""Common error envelope for the site's JSON endpoints."""
from django.http import JsonResponse


def json_error(message, status=400):
    return JsonResponse({'error': str(message)}, status=status)
