from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import PasswordResetConfirmView, PasswordResetView
from django.core.cache import cache
from django.urls import reverse_lazy
from django.shortcuts import render, redirect
from django.contrib.auth import authenticate, login, logout
from django.http import HttpResponse

from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters

from .email_codes import verify_email
from .forms import CustomUserCreationForm
from .models import User


class RequestPasswordReset(PasswordResetView):
    template_name = 'accounts/password_reset.html'
    email_template_name = 'accounts/password_reset_email.txt'
    subject_template_name = 'accounts/password_reset_subject.txt'
    success_url = reverse_lazy('accounts:password_reset_done')

    def form_valid(self, form):
        email = form.cleaned_data['email'].casefold()
        key = salted_hmac('accounts.reset', email, algorithm='sha256').hexdigest()
        if not cache.add('password-reset:' + key, True, timeout=60):
            return redirect(self.success_url)
        return super().form_valid(form)


class ConfirmPasswordReset(PasswordResetConfirmView):
    template_name = 'accounts/password_reset.html'
    success_url = reverse_lazy('accounts:password_reset_complete')
    extra_context = {'stage': 'confirm'}

    def get_user(self, uidb64):
        user = super().get_user(uidb64)
        if user and user.is_active and not user.delete_after and user.has_usable_password():
            return user
        return None

# Create your views here.
def login_view(request):

    #prevents access by logged in users
    if request.user.is_authenticated:
        return redirect('dashboard:index')

    if request.method == 'POST':
        username = request.POST['username']
        password = request.POST['password']
        user = authenticate(request, username=username, password=password)

        if user is not None:
            login(request, user)
            return redirect('dashboard:index')
        else:
            return render(request, 'accounts/login.html', {
                'message': 'Invalid username and/or password'
            })
    elif request.method == 'GET':
        return render(request, 'accounts/login.html')

def logout_view(request):
    logout(request)
    return redirect('accounts:login')

def register_view(request):

    #prevents access by logged in users
    if request.user.is_authenticated:
        return redirect('dashboard:index')

    if request.method == 'POST':
        form = CustomUserCreationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            return redirect('dashboard:index')
        else:
            #checks if username is taken
            username = request.POST.get('username', '')
            if User.objects.filter(username=username).exists():
                return render(request, 'accounts/register.html', {
                    'form': form,
                    'message': 'Username has already been taken'
                })
            #checks if email is taken
            email = request.POST.get('email', '')
            if User.objects.filter(email=email).exists():
                return render(request, 'accounts/register.html', {
                    'form': form,
                    'message': 'Email address is already in use'
                })
            password1 = request.POST.get('password1', '')
            confirm = request.POST.get('password2', '')
            if password1 != confirm:
                return render(request, 'accounts/register.html', {
                    'form': form,
                    'message': 'Passwords do not match'
                })

            #fall back to showing Django's actual validation errors
            error_messages = []
            for field, errors in form.errors.items():
                for error in errors:
                    error_messages.append(error)
            message = ' '.join(error_messages) if error_messages else 'An unknown error occured.'

            return render(request, 'accounts/register.html', {
                'form': form,
                'message': message
                })
    elif request.method == 'GET':
        form = CustomUserCreationForm()
        return render(request, 'accounts/register.html', {'form': form})

@never_cache
@sensitive_post_parameters('passkey', 'code')
@login_required
def admin_login_view(request):
    if request.user.role == 'admin':
        return redirect('dashboard:admin')
    if request.method == 'POST':
        key = settings.ADMIN_PASSKEY
        followup = 'code' in request.POST or 'resend' in request.POST
        if not key or not (followup or constant_time_compare(request.POST.get('passkey', ''), key)):
            return render(request, 'accounts/admin_login.html', {'message': 'Incorrect passkey'})
        challenge = verify_email(request, 'admin', key)
        if challenge is not None:
            return challenge
        request.user.role = 'admin'
        request.user.admin_token_hash = ''
        request.user.admin_token_created = None
        request.user.admin_requested_by = None
        request.user.admin_change_id = None
        request.user.save(update_fields=['role', 'admin_token_hash', 'admin_token_created',
                                         'admin_requested_by', 'admin_change_id'])
        request.session.cycle_key()
        request.session['is_admin'] = True
        return redirect('dashboard:admin')
    return render(request, 'accounts/admin_login.html')
