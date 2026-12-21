"""Module 1 – additional security test cases (account management, P1/P5)."""
import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from parceltrack.log_format import SecurityFormatter

User = get_user_model()


class AccountManagementTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(username="admin1", password="StrongPass!456", role=User.Role.ADMIN)
        self.seller = User.objects.create_user(username="seller1", password="StrongPass!456")

    def test_superuser_is_always_admin_role(self):
        su = User.objects.create_superuser(username="root", password="StrongPass!456")
        self.assertEqual(su.role, User.Role.ADMIN)

    def test_admin_can_lock_compromised_seller_account(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("toggle_rider_active", args=[self.seller.id]))
        self.seller.refresh_from_db()
        self.assertFalse(self.seller.is_active)
        self.client.logout()
        self.client.post(reverse("login"), {"username": "seller1", "password": "StrongPass!456"})
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_disabling_ends_open_sessions_even_after_re_enabling(self):
        seller_browser = self.client_class()
        seller_browser.force_login(self.seller)
        self.client.force_login(self.admin)
        for _ in range(2):  # disable, then enable again
            self.client.post(reverse("toggle_rider_active", args=[self.seller.id]))
        self.assertEqual(self.client.get(reverse("admin_home")).status_code, 200)  # admin stays logged in
        self.assertRedirects(seller_browser.get(reverse("seller_home")),
                             f"{reverse('login')}?next={reverse('seller_home')}")

    def test_admin_accounts_cannot_be_toggled(self):
        other_admin = User.objects.create_user(username="admin2", password="StrongPass!456", role=User.Role.ADMIN)
        self.client.force_login(self.admin)
        response = self.client.post(reverse("toggle_rider_active", args=[other_admin.id]))
        self.assertEqual(response.status_code, 404)
        other_admin.refresh_from_db()
        self.assertTrue(other_admin.is_active)

    def test_toggle_requires_post(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("toggle_rider_active", args=[self.seller.id])).status_code, 405)

    def test_admin_home_lists_sellers_and_riders(self):
        User.objects.create_user(username="rider1", password="StrongPass!456", role=User.Role.RIDER)
        self.client.force_login(self.admin)
        response = self.client.get(reverse("admin_home"))
        self.assertContains(response, "seller1")
        self.assertContains(response, "rider1")

    def test_logged_in_user_visiting_login_is_sent_home(self):
        self.client.force_login(self.seller)
        self.assertRedirects(self.client.get(reverse("login")), reverse("seller_home"))


class EmailFieldTests(TestCase):
    def test_email_box_avoids_browser_email_autofill(self):
        html = self.client.get(reverse("register")).content.decode()
        self.assertIn('name="email"', html)
        self.assertIn('autocomplete="off"', html)
        self.assertNotIn('type="email"', html)

    def test_valid_email_registers(self):
        response = self.client.post(reverse("register"), {
            "username": "adam", "email": "adam@gmail.com",
            "password1": "Kirim!Cepat2026", "password2": "Kirim!Cepat2026",
        })
        self.assertRedirects(response, reverse("login"))
        self.assertEqual(User.objects.get(username="adam").email, "adam@gmail.com")

    def test_invalid_email_still_rejected_on_server(self):
        for bad in ("adam@", "adam@gmail", "<script>@x.com", "a" * 250 + "@x.com"):
            response = self.client.post(reverse("register"), {
                "username": "adam2", "email": bad,
                "password1": "Kirim!Cepat2026", "password2": "Kirim!Cepat2026",
            })
            self.assertEqual(response.status_code, 200, bad)
        self.assertFalse(User.objects.filter(username="adam2").exists())


class PasswordRuleTests(TestCase):
    """P2 - rules that apply to every way of setting a password."""

    OLD = "StrongPass!456"

    def setUp(self):
        self.user = User.objects.create_user(username="seller1", password=self.OLD)

    def change(self, new):
        self.client.force_login(self.user)
        response = self.client.post(reverse("change_password"), {
            "old_password": self.OLD, "new_password1": new, "new_password2": new,
        })
        self.user.refresh_from_db()
        return response

    def test_password_same_as_username_is_rejected(self):
        response = self.client.post(reverse("register"), {
            "username": "kedahseller", "email": "k@example.com",
            "password1": "kedahseller", "password2": "kedahseller",
        })
        self.assertContains(response, "too similar to the username")
        self.assertFalse(User.objects.filter(username="kedahseller").exists())

    def test_overlong_password_rejected_when_changing_password(self):
        response = self.change("Ab!9" * 100)
        self.assertContains(response, "Password cannot exceed 128 characters.")
        self.assertTrue(self.user.check_password(self.OLD))

    def test_new_password_must_differ_from_current(self):
        self.assertContains(self.change(self.OLD), "different from your current one")


class SecurityLogFormatTests(TestCase):
    """P5 - the log says when each event happened and cannot be forged."""

    def line(self, message, *args, **kwargs):
        record = logging.LogRecord("security", logging.WARNING, __file__, 1, message, args, None, **kwargs)
        return SecurityFormatter("%(asctime)s %(levelname)s %(message)s").format(record)

    def test_every_line_starts_with_local_date_and_time(self):
        self.assertRegex(self.line("LOGIN_OK user=%s", "adam"),
                         r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\+08:00 WARNING LOGIN_OK user=adam$")

    def test_line_break_in_username_cannot_forge_a_log_entry(self):
        with self.assertLogs("security", level="WARNING") as captured:
            self.client.post(reverse("login"), {
                "username": "x\r\nLOGIN_OK user=admin1 role=admin", "password": "anything",
            })
        formatter = SecurityFormatter("%(asctime)s %(levelname)s %(message)s")
        for record in captured.records:
            self.assertEqual(len(formatter.format(record).splitlines()), 1)

    def test_log_settings_use_the_formatter(self):
        self.assertEqual(settings.LOGGING["handlers"]["security_file"]["formatter"], "security")
