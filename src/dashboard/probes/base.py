from django.test import TestCase
from django.urls import reverse

from accounts.models import User


def url(name, *args):
    return reverse(name if ':' in name else 'landing_page:' + name, args=args)


class ScenarioCase(TestCase):
    def setUp(self):
        self.actor = User.objects.create_user(username='actor', role='admin', email='actor@example.com')
        self.member = User.objects.create_user(username='member', email='member@example.com')
        self.signup = dict(username='visitor', first_name='Jo', last_name='Doe',
                           email='jo@example.com', password1='Blue-test42!', password2='Blue-test42!')

    def page(self, name, *args):
        response = self.client.get(url(name, *args))
        self.assertEqual(response.status_code, 200)
        return response.content.decode()
