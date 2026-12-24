from .testing import run_checks
from django.urls import path, include
from . import console, console_docs, views

app_name = 'dashboard'

urlpatterns = [
    path('', views.index, name='index'),
    path('admin/console/source/<int:project_id>/', console.source, name='console_source'),
    path('admin/console/', views.admin_console, name='admin_console'),
    path('admin/console/docs/', console_docs.reference, name='console_docs'),
    path('admin/testing/', run_checks, name='run_checks'),
    path('admin/', views.admin_index, name='admin'),
    path('admin/delete/<int:user_id>/', views.admin_delete_user, name='admin_delete_user'),
    path('admin/users/<int:user_id>/request-admin/', views.request_admin_role, name='request_admin_role'),
    path('admin/users/<int:user_id>/make-user/', views.make_regular_user, name='make_regular_user'),
    path('confirm-admin/<str:token>/', views.confirm_admin, name='confirm_admin'),
]
