from django.urls import path
from django.contrib.auth.views import PasswordResetCompleteView, PasswordResetDoneView
from . import views

app_name = 'accounts'

urlpatterns = [
    path('login/', views.login_view, name='login'),
    path('password-reset/', views.RequestPasswordReset.as_view(), name='password_reset'),
    path('password-reset/sent/', PasswordResetDoneView.as_view(
        template_name='accounts/password_reset.html', extra_context={'stage': 'sent'},
    ), name='password_reset_done'),
    path('password-reset/confirm/<uidb64>/<token>/', views.ConfirmPasswordReset.as_view(),
         name='password_reset_confirm'),
    path('password-reset/complete/', PasswordResetCompleteView.as_view(
        template_name='accounts/password_reset.html', extra_context={'stage': 'complete'},
    ), name='password_reset_complete'),
    path('logout/', views.logout_view, name='logout'),
    path('register/', views.register_view, name='register'),
    path('admin-login/', views.admin_login_view, name='admin_login'),
]
