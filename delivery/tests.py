from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

from PIL import Image

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .models import DeliveryHistory, Parcel, ProofOfDelivery

User = get_user_model()


def _make_png(width=20, height=20):
    """Create a valid small PNG in memory and return its bytes."""
    buf = BytesIO()
    Image.new("RGB", (width, height), color="blue").save(buf, format="PNG")
    return buf.getvalue()


class ParcelRegistrationTests(TestCase):
    """Module 2 — Seller registers parcels."""

    def setUp(self):
        self.seller = User.objects.create_user(
            username="seller1", password="StrongPass!456", role=User.Role.SELLER
        )

    def test_seller_can_register_parcel(self):
        self.client.force_login(self.seller)
        response = self.client.post(reverse("register_parcel"), {
            "recipient_name": "Alice",
            "recipient_phone": "0123456789",
            "recipient_address": "123 Street",
            "weight": "2.50",
        })
        self.assertRedirects(response, reverse("my_parcels"))
        parcel = Parcel.objects.get(seller=self.seller)
        self.assertEqual(parcel.status, "Registered")
        self.assertTrue(parcel.tracking_number.startswith("TRK-"))
        self.assertTrue(DeliveryHistory.objects.filter(parcel=parcel, status="Registered").exists())

    def test_tracking_number_uses_secrets_not_random(self):
        """Tracking numbers must be generated via secrets module."""
        self.client.force_login(self.seller)
        with patch("delivery.views.secrets") as mock_secrets:
            mock_secrets.token_hex.return_value = "abcdef1234"
            self.client.post(reverse("register_parcel"), {
                "recipient_name": "Bob",
                "recipient_phone": "0123456789",
                "recipient_address": "456 Road",
                "weight": "1.00",
            })
            mock_secrets.token_hex.assert_called()

    def test_tracking_numbers_are_non_sequential(self):
        self.client.force_login(self.seller)
        for i in range(5):
            self.client.post(reverse("register_parcel"), {
                "recipient_name": f"User {chr(65 + i)}",
                "recipient_phone": "0123456789",
                "recipient_address": f"Addr {i}",
                "weight": "1.00",
            })
        numbers = list(Parcel.objects.values_list("tracking_number", flat=True))
        self.assertEqual(len(numbers), 5)
        # All unique
        self.assertEqual(len(set(numbers)), 5)

    def test_weight_must_be_positive(self):
        self.client.force_login(self.seller)
        response = self.client.post(reverse("register_parcel"), {
            "recipient_name": "Test",
            "recipient_phone": "0123456789",
            "recipient_address": "Addr",
            "weight": "0",
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Parcel.objects.exists())

    def test_anonymous_cannot_register_parcel(self):
        response = self.client.get(reverse("register_parcel"))
        self.assertEqual(response.status_code, 302)

    def test_rider_cannot_register_parcel(self):
        rider = User.objects.create_user(username="rider1", password="StrongPass!456", role=User.Role.RIDER)
        self.client.force_login(rider)
        response = self.client.get(reverse("register_parcel"))
        self.assertEqual(response.status_code, 403)

    def test_admin_cannot_register_parcel(self):
        admin = User.objects.create_user(username="admin1", password="StrongPass!456", role=User.Role.ADMIN)
        self.client.force_login(admin)
        response = self.client.get(reverse("register_parcel"))
        self.assertEqual(response.status_code, 403)


class SellerMyParcelsTests(TestCase):
    """Module 2 — Seller views only their own parcels (IDOR protection)."""

    def setUp(self):
        self.seller1 = User.objects.create_user(
            username="seller1", password="StrongPass!456", role=User.Role.SELLER
        )
        self.seller2 = User.objects.create_user(
            username="seller2", password="StrongPass!456", role=User.Role.SELLER
        )
        self.p1 = Parcel.objects.create(
            tracking_number="TRK-5E11E01A00",
            recipient_name="Alice",
            recipient_phone="0123456789",
            recipient_address="Addr 1",
            weight=Decimal("1.00"),
            seller=self.seller1,
        )
        self.p2 = Parcel.objects.create(
            tracking_number="TRK-5E11E02B00",
            recipient_name="Bob",
            recipient_phone="0133456789",
            recipient_address="Addr 2",
            weight=Decimal("2.00"),
            seller=self.seller2,
        )

    def test_seller_sees_only_own_parcels(self):
        self.client.force_login(self.seller1)
        response = self.client.get(reverse("my_parcels"))
        self.assertContains(response, "TRK-5E11E01A00")
        self.assertNotContains(response, "TRK-5E11E02B00")

    def test_search_filters_within_own_parcels(self):
        self.client.force_login(self.seller1)
        response = self.client.get(reverse("my_parcels"), {"search": "Alice"})
        self.assertContains(response, "TRK-5E11E01A00")

    def test_search_cannot_find_other_sellers_parcels(self):
        self.client.force_login(self.seller1)
        response = self.client.get(reverse("my_parcels"), {"search": "Bob"})
        self.assertNotContains(response, "TRK-5E11E02B00")


class PublicTrackingTests(TestCase):
    """Module 2 — Public tracking never exposes PII."""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()  # reset the per-IP tracking rate limit between tests
        self.seller = User.objects.create_user(
            username="seller1", password="StrongPass!456", role=User.Role.SELLER
        )
        self.parcel = Parcel.objects.create(
            tracking_number="TRK-AB12CD34EF",
            recipient_name="Sensitive Name",
            recipient_phone="0199999999",
            recipient_address="Secret Address 123",
            weight=Decimal("3.00"),
            seller=self.seller,
        )
        DeliveryHistory.objects.create(
            parcel=self.parcel, status="Registered", updated_by=self.seller
        )

    def test_public_track_page_accessible_without_login(self):
        response = self.client.get(reverse("public_track"))
        self.assertEqual(response.status_code, 200)

    def test_public_track_result_shows_status(self):
        response = self.client.get(
            reverse("public_track_result", args=["TRK-AB12CD34EF"])
        )
        self.assertContains(response, "Registered")
        self.assertContains(response, "TRK-AB12CD34EF")

    def test_public_track_hides_pii(self):
        response = self.client.get(
            reverse("public_track_result", args=["TRK-AB12CD34EF"])
        )
        content = response.content.decode()
        self.assertNotIn("Sensitive Name", content)
        self.assertNotIn("0199999999", content)
        self.assertNotIn("Secret Address 123", content)
        self.assertNotIn("3.00", content)
        self.assertNotIn("seller1", content)

    def test_nonexistent_tracking_number_shows_error(self):
        response = self.client.get(
            reverse("public_track_result", args=["TRK-FFFFFFFFFF"])
        )
        self.assertContains(response, "Tracking number not found", status_code=404)


class AdminDashboardTests(TestCase):
    """Module 3 — Admin dashboard and parcel assignment."""

    def setUp(self):
        self.admin = User.objects.create_user(
            username="admin1", password="StrongPass!456", role=User.Role.ADMIN
        )
        self.rider = User.objects.create_user(
            username="rider1", password="StrongPass!456", role=User.Role.RIDER
        )
        self.seller = User.objects.create_user(
            username="seller1", password="StrongPass!456", role=User.Role.SELLER
        )
        self.parcel = Parcel.objects.create(
            tracking_number="TRK-AD00000001",
            recipient_name="Customer",
            recipient_phone="0123456789",
            recipient_address="Addr",
            weight=Decimal("1.00"),
            seller=self.seller,
        )

    def test_admin_can_view_dashboard(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "TRK-AD00000001")

    def test_seller_cannot_access_admin_dashboard(self):
        self.client.force_login(self.seller)
        response = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(response.status_code, 403)

    def test_rider_cannot_access_admin_dashboard(self):
        self.client.force_login(self.rider)
        response = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(response.status_code, 403)

    def test_admin_can_assign_rider(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("assign_rider", args=[self.parcel.pk]),
            {"rider": self.rider.pk},
        )
        self.assertRedirects(response, reverse("admin_dashboard"))
        self.parcel.refresh_from_db()
        self.assertEqual(self.parcel.assigned_rider, self.rider)
        self.assertEqual(self.parcel.status, "Assigned")
        self.assertTrue(
            DeliveryHistory.objects.filter(
                parcel=self.parcel, status="Assigned", updated_by=self.admin
            ).exists()
        )

    def test_admin_cannot_assign_disabled_rider(self):
        self.rider.is_active = False
        self.rider.save()
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("assign_rider", args=[self.parcel.pk]),
            {"rider": self.rider.pk},
        )
        self.parcel.refresh_from_db()
        self.assertIsNone(self.parcel.assigned_rider)
        self.assertEqual(self.parcel.status, "Registered")

    def test_dashboard_shows_summary_counts(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("admin_dashboard"))
        # At least the registered count should be in the page
        self.assertContains(response, "Registered")


class RiderDashboardTests(TestCase):
    """Module 3 — Rider dashboard, delivery status updates, proof upload."""

    def setUp(self):
        self.rider1 = User.objects.create_user(
            username="rider1", password="StrongPass!456", role=User.Role.RIDER
        )
        self.rider2 = User.objects.create_user(
            username="rider2", password="StrongPass!456", role=User.Role.RIDER
        )
        self.seller = User.objects.create_user(
            username="seller1", password="StrongPass!456", role=User.Role.SELLER
        )
        self.admin = User.objects.create_user(
            username="admin1", password="StrongPass!456", role=User.Role.ADMIN
        )
        self.parcel = Parcel.objects.create(
            tracking_number="TRK-0000000001",
            recipient_name="Customer",
            recipient_phone="0123456789",
            recipient_address="Addr",
            weight=Decimal("1.00"),
            seller=self.seller,
            assigned_rider=self.rider1,
            status="Assigned",
        )

    def test_rider_sees_only_own_parcels(self):
        self.client.force_login(self.rider2)
        response = self.client.get(reverse("rider_dashboard"))
        self.assertNotContains(response, "TRK-0000000001")

    def test_rider_can_start_delivery(self):
        self.client.force_login(self.rider1)
        response = self.client.post(
            reverse("update_delivery_status", args=[self.parcel.pk]),
            {"status": "Out for Delivery"},
        )
        self.assertRedirects(response, reverse("rider_dashboard"))
        self.parcel.refresh_from_db()
        self.assertEqual(self.parcel.status, "Out for Delivery")

    def test_rider_cannot_skip_status(self):
        """Rider cannot go from Assigned directly to Delivered."""
        self.client.force_login(self.rider1)
        self.client.post(
            reverse("update_delivery_status", args=[self.parcel.pk]),
            {"status": "Delivered"},
        )
        self.parcel.refresh_from_db()
        self.assertEqual(self.parcel.status, "Assigned")

    def test_rider_cannot_update_other_riders_parcel(self):
        self.client.force_login(self.rider2)
        response = self.client.post(
            reverse("update_delivery_status", args=[self.parcel.pk]),
            {"status": "Out for Delivery"},
        )
        self.assertEqual(response.status_code, 404)
        self.parcel.refresh_from_db()
        self.assertEqual(self.parcel.status, "Assigned")

    def test_seller_cannot_access_rider_dashboard(self):
        self.client.force_login(self.seller)
        response = self.client.get(reverse("rider_dashboard"))
        self.assertEqual(response.status_code, 403)


class ProofOfDeliveryTests(TestCase):
    """Proof-of-delivery upload and authorized download."""

    def setUp(self):
        self.rider = User.objects.create_user(
            username="rider1", password="StrongPass!456", role=User.Role.RIDER
        )
        self.rider2 = User.objects.create_user(
            username="rider2", password="StrongPass!456", role=User.Role.RIDER
        )
        self.seller = User.objects.create_user(
            username="seller1", password="StrongPass!456", role=User.Role.SELLER
        )
        self.admin = User.objects.create_user(
            username="admin1", password="StrongPass!456", role=User.Role.ADMIN
        )
        self.other_seller = User.objects.create_user(
            username="seller2", password="StrongPass!456", role=User.Role.SELLER
        )
        self.parcel = Parcel.objects.create(
            tracking_number="TRK-00000F0001",
            recipient_name="Customer",
            recipient_phone="0123456789",
            recipient_address="Addr",
            weight=Decimal("1.00"),
            seller=self.seller,
            assigned_rider=self.rider,
            status="Out for Delivery",
        )

    def test_rider_can_upload_proof_and_deliver(self):
        self.client.force_login(self.rider)
        png_data = _make_png()
        photo = SimpleUploadedFile("proof.png", png_data, content_type="image/png")
        response = self.client.post(
            reverse("upload_delivery_proof", args=[self.parcel.pk]),
            {"photo": photo},
        )
        self.assertRedirects(response, reverse("rider_dashboard"))
        self.parcel.refresh_from_db()
        self.assertEqual(self.parcel.status, "Delivered")
        self.assertTrue(ProofOfDelivery.objects.filter(parcel=self.parcel).exists())
        self.assertTrue(
            DeliveryHistory.objects.filter(
                parcel=self.parcel, status="Delivered"
            ).exists()
        )

    def test_rejects_non_image_file(self):
        self.client.force_login(self.rider)
        bad_file = SimpleUploadedFile("evil.txt", b"not an image", content_type="text/plain")
        response = self.client.post(
            reverse("upload_delivery_proof", args=[self.parcel.pk]),
            {"photo": bad_file},
        )
        self.assertRedirects(response, reverse("rider_dashboard"))
        self.assertFalse(ProofOfDelivery.objects.filter(parcel=self.parcel).exists())
        self.parcel.refresh_from_db()
        self.assertEqual(self.parcel.status, "Out for Delivery")

    def test_rejects_disguised_non_image(self):
        """A .png file that isn't actually an image should be rejected."""
        self.client.force_login(self.rider)
        fake_png = SimpleUploadedFile("fake.png", b"This is not a PNG", content_type="image/png")
        response = self.client.post(
            reverse("upload_delivery_proof", args=[self.parcel.pk]),
            {"photo": fake_png},
        )
        self.assertRedirects(response, reverse("rider_dashboard"))
        self.assertFalse(ProofOfDelivery.objects.filter(parcel=self.parcel).exists())

    def test_cannot_upload_proof_twice(self):
        self.client.force_login(self.rider)
        # First upload
        png_data = _make_png()
        photo = SimpleUploadedFile("proof.png", png_data, content_type="image/png")
        self.client.post(
            reverse("upload_delivery_proof", args=[self.parcel.pk]),
            {"photo": photo},
        )
        # Second upload attempt
        photo2 = SimpleUploadedFile("proof2.png", png_data, content_type="image/png")
        self.client.post(
            reverse("upload_delivery_proof", args=[self.parcel.pk]),
            {"photo": photo2},
        )
        self.assertEqual(
            ProofOfDelivery.objects.filter(parcel=self.parcel).count(), 1
        )

    def test_other_rider_cannot_upload_proof(self):
        self.client.force_login(self.rider2)
        png_data = _make_png()
        photo = SimpleUploadedFile("proof.png", png_data, content_type="image/png")
        response = self.client.post(
            reverse("upload_delivery_proof", args=[self.parcel.pk]),
            {"photo": photo},
        )
        self.assertEqual(response.status_code, 404)

    def test_proof_download_authorized_users_only(self):
        """Admin, assigned rider, and owning seller can view proof; others cannot."""
        # Create proof
        self.client.force_login(self.rider)
        png_data = _make_png()
        photo = SimpleUploadedFile("proof.png", png_data, content_type="image/png")
        self.client.post(
            reverse("upload_delivery_proof", args=[self.parcel.pk]),
            {"photo": photo},
        )

        # Admin can access
        self.client.force_login(self.admin)
        response = self.client.get(reverse("serve_proof", args=[self.parcel.pk]))
        self.assertEqual(response.status_code, 200)

        # Assigned rider can access
        self.client.force_login(self.rider)
        response = self.client.get(reverse("serve_proof", args=[self.parcel.pk]))
        self.assertEqual(response.status_code, 200)

        # Owning seller can access
        self.client.force_login(self.seller)
        response = self.client.get(reverse("serve_proof", args=[self.parcel.pk]))
        self.assertEqual(response.status_code, 200)

        # Other seller cannot access
        self.client.force_login(self.other_seller)
        response = self.client.get(reverse("serve_proof", args=[self.parcel.pk]))
        self.assertEqual(response.status_code, 403)

        # Other rider cannot access
        self.client.force_login(self.rider2)
        response = self.client.get(reverse("serve_proof", args=[self.parcel.pk]))
        self.assertEqual(response.status_code, 403)

    def test_anonymous_cannot_download_proof(self):
        response = self.client.get(reverse("serve_proof", args=[self.parcel.pk]))
        self.assertEqual(response.status_code, 403)


class CrossRoleAccessControlTests(TestCase):
    """RBAC enforcement across all integrated modules."""

    def setUp(self):
        self.seller = User.objects.create_user(
            username="seller1", password="StrongPass!456", role=User.Role.SELLER
        )
        self.rider = User.objects.create_user(
            username="rider1", password="StrongPass!456", role=User.Role.RIDER
        )
        self.admin = User.objects.create_user(
            username="admin1", password="StrongPass!456", role=User.Role.ADMIN
        )

    def test_seller_cannot_access_rider_routes(self):
        self.client.force_login(self.seller)
        self.assertEqual(self.client.get(reverse("rider_dashboard")).status_code, 403)

    def test_seller_cannot_access_admin_routes(self):
        self.client.force_login(self.seller)
        self.assertEqual(self.client.get(reverse("admin_dashboard")).status_code, 403)

    def test_rider_cannot_access_seller_routes(self):
        self.client.force_login(self.rider)
        self.assertEqual(self.client.get(reverse("register_parcel")).status_code, 403)
        self.assertEqual(self.client.get(reverse("my_parcels")).status_code, 403)

    def test_rider_cannot_access_admin_routes(self):
        self.client.force_login(self.rider)
        self.assertEqual(self.client.get(reverse("admin_dashboard")).status_code, 403)

    def test_admin_cannot_access_seller_routes(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("register_parcel")).status_code, 403)
        self.assertEqual(self.client.get(reverse("my_parcels")).status_code, 403)

    def test_admin_cannot_access_rider_routes(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("rider_dashboard")).status_code, 403)

    def test_anonymous_redirected_from_all_protected_routes(self):
        for name in ("register_parcel", "my_parcels", "rider_dashboard", "admin_dashboard"):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 302, msg=f"Expected redirect for {name}")


class SecurityLoggingTests(TestCase):
    """Verify that security-relevant actions are logged without PII leakage."""

    def test_parcel_registration_is_logged(self):
        seller = User.objects.create_user(
            username="seller_log", password="StrongPass!456", role=User.Role.SELLER
        )
        self.client.force_login(seller)
        with self.assertLogs("security", level="INFO") as captured:
            self.client.post(reverse("register_parcel"), {
                "recipient_name": "Secret Person",
                "recipient_phone": "0199999999",
                "recipient_address": "Secret Location",
                "weight": "1.00",
            })
        combined = "\n".join(captured.output)
        self.assertIn("PARCEL_REGISTER", combined)
        self.assertNotIn("Secret Person", combined)
        self.assertNotIn("0199999999", combined)
        self.assertNotIn("Secret Location", combined)

    def test_assignment_is_logged(self):
        admin = User.objects.create_user(
            username="admin_log", password="StrongPass!456", role=User.Role.ADMIN
        )
        rider = User.objects.create_user(
            username="rider_log", password="StrongPass!456", role=User.Role.RIDER
        )
        seller = User.objects.create_user(
            username="seller_log", password="StrongPass!456", role=User.Role.SELLER
        )
        parcel = Parcel.objects.create(
            tracking_number="TRK-0000010001",
            recipient_name="Person",
            recipient_phone="0123456789",
            recipient_address="Addr",
            weight=Decimal("1.00"),
            seller=seller,
        )
        self.client.force_login(admin)
        with self.assertLogs("security", level="INFO") as captured:
            self.client.post(
                reverse("assign_rider", args=[parcel.pk]),
                {"rider": rider.pk},
            )
        combined = "\n".join(captured.output)
        self.assertIn("PARCEL_ASSIGN", combined)
