"""Module 1 – additional security test cases (account management, P1/P5)."""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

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
