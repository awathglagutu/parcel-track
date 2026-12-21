"""Modules 2 and 3 – additional security test cases.

Covers: server-side validation (phone, weight, name, address), IDOR on the parcel
detail page, SQL injection / XSS in search and tracking fields, tracking-number
format validation and rate limiting, reassignment rules, photo re-encoding and
the P3 data-retention command. All data here is fictional (P4).
"""
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal
from io import BytesIO, StringIO

from PIL import Image

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.storage import FileSystemStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import DeliveryHistory, Parcel, ProofOfDelivery

User = get_user_model()
VALID = {"recipient_name": "Siti Aminah", "recipient_phone": "012-345 6789",
         "recipient_address": "12 Jalan Test, 05000 Alor Setar", "weight": "1.50"}


def make_parcel(seller, number="TRK-1234567890", status="Registered", rider=None, name="Test Person",
                address="1 Jalan Contoh"):
    p = Parcel.objects.create(tracking_number=number, recipient_name=name, recipient_phone="0123456789",
                              recipient_address=address, weight=Decimal("1.00"), seller=seller,
                              status=status, assigned_rider=rider)
    DeliveryHistory.objects.create(parcel=p, status="Registered", updated_by=seller)
    return p


class ParcelValidationTests(TestCase):
    """Module 2 – invalid input is rejected on the server."""

    def setUp(self):
        self.seller = User.objects.create_user(username="s1", password="StrongPass!456")
        self.client.force_login(self.seller)

    def post(self, **changes):
        return self.client.post(reverse("register_parcel"), {**VALID, **changes})

    def test_valid_parcel_phone_is_normalised(self):
        self.assertRedirects(self.post(), reverse("my_parcels"))
        self.assertEqual(Parcel.objects.get().recipient_phone, "0123456789")

    def test_invalid_phone_formats_rejected(self):
        for phone in ("abc", "123", "01234567890123", "' OR 1=1--", "+44 20 7946 0958"):
            self.assertEqual(self.post(recipient_phone=phone).status_code, 200, phone)
        self.assertFalse(Parcel.objects.exists())

    def test_negative_non_numeric_and_too_heavy_weight_rejected(self):
        for weight in ("-1", "0", "abc", "1e9", "51"):
            self.assertEqual(self.post(weight=weight).status_code, 200, weight)
        self.assertFalse(Parcel.objects.exists())

    def test_overlong_address_and_name_rejected(self):
        self.assertEqual(self.post(recipient_address="A" * 301).status_code, 200)
        self.assertEqual(self.post(recipient_name="B" * 101).status_code, 200)
        self.assertFalse(Parcel.objects.exists())

    def test_script_in_name_rejected(self):
        self.post(recipient_name="<script>alert(1)</script>")
        self.assertFalse(Parcel.objects.exists())

    def test_xss_in_address_is_stored_but_output_encoded(self):
        self.post(recipient_address="<script>alert('x')</script> Jalan 1")
        parcel = Parcel.objects.get()
        response = self.client.get(reverse("parcel_detail", args=[parcel.pk]))
        self.assertNotContains(response, "<script>alert('x')</script>")
        self.assertContains(response, "&lt;script&gt;")


class ParcelDetailAccessTests(TestCase):
    """Module 2/3 – changing the parcel ID in the URL (IDOR)."""

    def setUp(self):
        self.s1 = User.objects.create_user(username="s1", password="StrongPass!456")
        self.s2 = User.objects.create_user(username="s2", password="StrongPass!456")
        self.r1 = User.objects.create_user(username="r1", password="StrongPass!456", role=User.Role.RIDER)
        self.r2 = User.objects.create_user(username="r2", password="StrongPass!456", role=User.Role.RIDER)
        self.admin = User.objects.create_user(username="a1", password="StrongPass!456", role=User.Role.ADMIN)
        self.parcel = make_parcel(self.s1, status="Assigned", rider=self.r1, address="Secret Addr 9")
        self.url = reverse("parcel_detail", args=[self.parcel.pk])

    def test_owner_seller_assigned_rider_and_admin_can_view(self):
        for user in (self.s1, self.r1, self.admin):
            self.client.force_login(user)
            self.assertContains(self.client.get(self.url), "Secret Addr 9")

    def test_other_seller_gets_404(self):
        self.client.force_login(self.s2)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)
        self.assertNotContains(response, "Secret Addr 9", status_code=404)

    def test_unassigned_rider_gets_404(self):
        self.client.force_login(self.r2)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_anonymous_redirected_to_login(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_idor_attempt_is_logged(self):
        self.client.force_login(self.s2)
        with self.assertLogs("security", level="WARNING") as logs:
            self.client.get(self.url)
        self.assertIn("IDOR_BLOCKED", "\n".join(logs.output))


class SearchInjectionTests(TestCase):
    def setUp(self):
        self.s1 = User.objects.create_user(username="s1", password="StrongPass!456")
        self.s2 = User.objects.create_user(username="s2", password="StrongPass!456")
        make_parcel(self.s1, "TRK-AAAAAAAAAA", name="Alice Tan")
        make_parcel(self.s2, "TRK-BBBBBBBBBB", name="Bob Lim")
        self.client.force_login(self.s1)

    def test_sql_injection_in_search_returns_nothing_extra(self):
        response = self.client.get(reverse("my_parcels"), {"search": "' OR '1'='1"})
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "TRK-BBBBBBBBBB")
        self.assertNotContains(response, "TRK-AAAAAAAAAA")

    def test_overlong_search_rejected_safely(self):
        response = self.client.get(reverse("my_parcels"), {"search": "x" * 500})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "100 characters or fewer")

    def test_xss_in_search_is_encoded(self):
        response = self.client.get(reverse("my_parcels"), {"search": "<img src=x onerror=alert(1)>"})
        self.assertNotContains(response, "<img src=x onerror=alert(1)>")


class PublicTrackingSecurityTests(TestCase):
    """Module 2 – public tracking page."""

    def setUp(self):
        cache.clear()
        seller = User.objects.create_user(username="s1", password="StrongPass!456")
        self.parcel = make_parcel(seller, "TRK-0A1B2C3D4E", name="Private Name", address="Private Addr")

    def track(self, value):
        return self.client.get(reverse("public_track"), {"tracking_number": value})

    def test_valid_lookup_shows_history_without_pii(self):
        response = self.track("trk-0a1b2c3d4e")  # lower-case is normalised
        self.assertContains(response, "Registered")
        self.assertNotContains(response, "Private Name")
        self.assertNotContains(response, "Private Addr")
        self.assertNotContains(response, "0123456789")

    def test_guessed_sequential_number_gets_generic_message(self):
        response = self.track("TRK-0A1B2C3D4F")
        self.assertContains(response, "Tracking number not found", status_code=404)

    def test_sql_injection_in_tracking_field_rejected_by_format(self):
        response = self.track("' OR 1=1--")
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "TRK-1A2B3C4D5E", status_code=400)

    def test_xss_in_tracking_field_is_rejected_and_encoded(self):
        response = self.track("<script>alert(1)</script>")
        self.assertEqual(response.status_code, 400)
        self.assertNotContains(response, "<script>alert(1)</script>", status_code=400)

    def test_overlong_and_wrong_format_rejected(self):
        for value in ("TRK-" + "A" * 200, "ABC-1234567890", "TRK-12345"):
            self.assertEqual(self.track(value).status_code, 400, value)

    @override_settings(TRACK_RATE_LIMIT=5)
    def test_many_rapid_lookups_are_rate_limited(self):
        codes = [self.track("TRK-%010X" % i).status_code for i in range(8)]
        self.assertEqual(codes[:5], [404] * 5)
        self.assertEqual(codes[5:], [429] * 3)
        # the real number is blocked too until the window passes
        self.assertEqual(self.track("TRK-0A1B2C3D4E").status_code, 429)


class AssignmentRuleTests(TestCase):
    """Module 3 – only Admin assigns; finished parcels cannot be reassigned."""

    def setUp(self):
        self.seller = User.objects.create_user(username="s1", password="StrongPass!456")
        self.rider = User.objects.create_user(username="r1", password="StrongPass!456", role=User.Role.RIDER)
        self.admin = User.objects.create_user(username="a1", password="StrongPass!456", role=User.Role.ADMIN)

    def test_delivered_parcel_cannot_be_reassigned(self):
        parcel = make_parcel(self.seller, status="Delivered", rider=self.rider)
        other = User.objects.create_user(username="r2", password="StrongPass!456", role=User.Role.RIDER)
        self.client.force_login(self.admin)
        self.client.post(reverse("assign_rider", args=[parcel.pk]), {"rider": other.pk})
        parcel.refresh_from_db()
        self.assertEqual(parcel.status, "Delivered")
        self.assertEqual(parcel.assigned_rider, self.rider)

    def test_rider_cannot_assign_parcels(self):
        parcel = make_parcel(self.seller)
        self.client.force_login(self.rider)
        response = self.client.post(reverse("assign_rider", args=[parcel.pk]), {"rider": self.rider.pk})
        self.assertEqual(response.status_code, 403)
        parcel.refresh_from_db()
        self.assertIsNone(parcel.assigned_rider)

    def test_dashboard_status_filter(self):
        make_parcel(self.seller, "TRK-1111111111")
        make_parcel(self.seller, "TRK-2222222222", status="Failed")
        self.client.force_login(self.admin)
        response = self.client.get(reverse("admin_dashboard"), {"status": "Failed"})
        self.assertContains(response, "TRK-2222222222")
        self.assertNotContains(response, "TRK-1111111111")

    def test_sql_injection_in_parcel_id_does_not_resolve(self):
        self.client.force_login(self.admin)
        response = self.client.get("/parcels/1%20OR%201=1/")
        self.assertEqual(response.status_code, 404)


class ProofPhotoHardeningTests(TestCase):
    """Module 3 – uploaded photos are re-encoded and renamed."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.field = ProofOfDelivery._meta.get_field("photo")
        self._old_storage = self.field.storage
        self.field.storage = FileSystemStorage(location=self.tmp)
        seller = User.objects.create_user(username="s1", password="StrongPass!456")
        self.rider = User.objects.create_user(username="r1", password="StrongPass!456", role=User.Role.RIDER)
        self.parcel = make_parcel(seller, status="Out for Delivery", rider=self.rider)
        self.client.force_login(self.rider)

    def tearDown(self):
        self.field.storage = self._old_storage
        shutil.rmtree(self.tmp, ignore_errors=True)

    def upload(self, data, name, ctype):
        return self.client.post(reverse("upload_delivery_proof", args=[self.parcel.pk]),
                                {"photo": SimpleUploadedFile(name, data, content_type=ctype)})

    def test_jpeg_named_png_is_stored_with_real_extension_and_no_exif(self):
        buf = BytesIO()
        img = Image.new("RGB", (30, 30), "red")
        exif = Image.Exif()
        exif[0x010F] = "SecretCameraMaker"
        img.save(buf, format="JPEG", exif=exif.tobytes())
        self.upload(buf.getvalue(), "photo.png", "image/png")
        proof = ProofOfDelivery.objects.get(parcel=self.parcel)
        self.assertTrue(proof.photo.name.endswith(".jpg"))
        self.assertNotIn("photo", proof.photo.name.split("/")[-1])  # original name discarded
        with proof.photo.open("rb") as f:
            self.assertNotIn(b"SecretCameraMaker", f.read())

    def test_php_payload_appended_to_png_is_stripped(self):
        buf = BytesIO()
        Image.new("RGB", (10, 10), "blue").save(buf, format="PNG")
        self.upload(buf.getvalue() + b"<?php system($_GET['c']); ?>", "shell.php.png", "image/png")
        proof = ProofOfDelivery.objects.get(parcel=self.parcel)
        self.assertTrue(proof.photo.name.endswith(".png"))
        with proof.photo.open("rb") as f:
            self.assertNotIn(b"<?php", f.read())

    def test_gif_rejected(self):
        buf = BytesIO()
        Image.new("RGB", (10, 10)).save(buf, format="GIF")
        self.upload(buf.getvalue(), "a.gif", "image/gif")
        self.assertFalse(ProofOfDelivery.objects.exists())

    def test_missing_photo_file_gives_404_not_500(self):
        buf = BytesIO()
        Image.new("RGB", (10, 10)).save(buf, format="PNG")
        self.upload(buf.getvalue(), "a.png", "image/png")
        proof = ProofOfDelivery.objects.get(parcel=self.parcel)
        proof.photo.storage.delete(proof.photo.name)
        self.assertEqual(self.client.get(reverse("serve_proof", args=[self.parcel.pk])).status_code, 404)


class DataRetentionTests(TestCase):
    """P3 – recipient data anonymised 12 months after delivery."""

    def test_old_delivered_parcels_are_anonymised(self):
        seller = User.objects.create_user(username="s1", password="StrongPass!456")
        old = make_parcel(seller, "TRK-0000000AAA", status="Delivered")
        recent = make_parcel(seller, "TRK-0000000BBB", status="Delivered")
        DeliveryHistory.objects.filter(parcel=old).update(updated_at=timezone.now() - timedelta(days=400))
        call_command("anonymise_old_parcels", stdout=StringIO())
        old.refresh_from_db()
        recent.refresh_from_db()
        self.assertEqual(old.recipient_name, "[anonymised]")
        self.assertEqual(old.recipient_address, "[anonymised]")
        self.assertEqual(recent.recipient_name, "Test Person")


def photo_file(fmt="PNG", size=(20, 10), name="photo.png", exif=None):
    buf = BytesIO()
    Image.new("RGB", size, "red").save(buf, format=fmt, **({"exif": exif} if exif else {}))
    return SimpleUploadedFile(name, buf.getvalue())


class DeliveryOutcomeTests(TestCase):
    """Module 3 - recording Delivered or Failed, with a photo."""

    def setUp(self):
        self.seller = User.objects.create_user(username="s1", password="StrongPass!456")
        self.rider = User.objects.create_user(username="r1", password="StrongPass!456", role=User.Role.RIDER)
        self.rider2 = User.objects.create_user(username="r2", password="StrongPass!456", role=User.Role.RIDER)
        self.admin = User.objects.create_user(username="a1", password="StrongPass!456", role=User.Role.ADMIN)
        self.parcel = make_parcel(self.seller, status="Out for Delivery", rider=self.rider)

    def fail(self, **data):
        self.client.force_login(self.rider)
        response = self.client.post(reverse("update_delivery_status", args=[self.parcel.pk]),
                                    {"status": "Failed", **data})
        self.parcel.refresh_from_db()
        return response

    def assign(self, rider):
        self.client.force_login(self.admin)
        self.client.post(reverse("assign_rider", args=[self.parcel.pk]), {"rider": rider.pk})
        self.parcel.refresh_from_db()

    def test_failed_can_be_recorded_with_a_photo(self):
        self.fail(photo=photo_file())
        self.assertEqual(self.parcel.status, "Failed")
        self.assertEqual(self.parcel.proof.uploaded_by, self.rider)

    def test_failed_can_be_recorded_without_a_photo(self):
        self.fail()
        self.assertEqual(self.parcel.status, "Failed")
        self.assertFalse(ProofOfDelivery.objects.exists())

    def test_failed_with_a_fake_photo_changes_nothing(self):
        self.fail(photo=SimpleUploadedFile("shell.php.jpg", b"<?php system('id'); ?>"))
        self.assertEqual(self.parcel.status, "Out for Delivery")
        self.assertFalse(ProofOfDelivery.objects.exists())

    def test_second_attempt_can_be_delivered_and_replaces_the_failed_photo(self):
        self.fail(photo=photo_file())
        proof = self.parcel.proof
        storage, first = proof.photo.storage, proof.photo.name
        self.assign(self.rider2)
        self.client.force_login(self.rider2)
        self.client.post(reverse("update_delivery_status", args=[self.parcel.pk]), {"status": "Out for Delivery"})
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("upload_delivery_proof", args=[self.parcel.pk]), {"photo": photo_file()})
        self.parcel.refresh_from_db()
        self.assertEqual(self.parcel.status, "Delivered")
        proof = ProofOfDelivery.objects.get(parcel=self.parcel)
        self.assertEqual(proof.uploaded_by, self.rider2)
        self.assertNotEqual(proof.photo.name, first)
        self.assertFalse(storage.exists(first))

    def test_delivered_cannot_be_set_without_the_photo_step(self):
        self.client.force_login(self.rider)
        self.client.post(reverse("update_delivery_status", args=[self.parcel.pk]), {"status": "Delivered"})
        self.parcel.refresh_from_db()
        self.assertEqual(self.parcel.status, "Out for Delivery")

    def test_delivered_is_logged_as_a_status_change_without_personal_data(self):
        self.client.force_login(self.rider)
        with self.assertLogs("security", level="INFO") as captured:
            self.client.post(reverse("upload_delivery_proof", args=[self.parcel.pk]), {"photo": photo_file()})
        text = "\n".join(captured.output)
        self.assertIn("PARCEL_STATUS tracking=TRK-1234567890 status=Delivered rider=r1", text)
        for private in ("Test Person", "0123456789", "Jalan Contoh"):
            self.assertNotIn(private, text)

    def test_sideways_phone_photo_is_stored_upright(self):
        exif = Image.Exif()
        exif[0x0112] = 6  # "rotate 90 degrees to display"
        self.client.force_login(self.rider)
        self.client.post(reverse("upload_delivery_proof", args=[self.parcel.pk]),
                         {"photo": photo_file("JPEG", (60, 30), "p.jpg", exif)})
        with self.parcel.proof.photo.open("rb") as f:
            stored = Image.open(BytesIO(f.read()))
        self.assertEqual(stored.size, (30, 60))

    def test_parcel_out_with_an_active_rider_cannot_be_reassigned(self):
        self.assign(self.rider2)
        self.assertEqual(self.parcel.assigned_rider, self.rider)
        self.assertEqual(self.parcel.status, "Out for Delivery")

    def test_parcel_out_with_a_disabled_rider_can_be_reassigned(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("toggle_rider_active", args=[self.rider.pk]), follow=True)
        self.assertContains(response, "1 undelivered parcel(s) are still with")
        self.assertContains(self.client.get(reverse("admin_dashboard")), "Reassign")
        self.assign(self.rider2)
        self.assertEqual(self.parcel.assigned_rider, self.rider2)
        self.assertEqual(self.parcel.status, "Assigned")

    def test_assigning_the_same_rider_twice_adds_no_history(self):
        parcel = make_parcel(self.seller, "TRK-0000000CCC")
        self.client.force_login(self.admin)
        for _ in range(2):
            self.client.post(reverse("assign_rider", args=[parcel.pk]), {"rider": self.rider.pk})
        self.assertEqual(parcel.history.filter(status="Assigned").count(), 1)


class DjangoAdminAccessTests(TestCase):
    """Section 5 - Admin may view parcels but not register them or change a delivery status."""

    def setUp(self):
        self.root = User.objects.create_superuser(username="root1", password="StrongPass!456")
        self.seller = User.objects.create_user(username="s1", password="StrongPass!456")
        self.parcel = make_parcel(self.seller)
        self.client.force_login(self.root)

    def test_parcels_can_be_viewed_but_not_added_changed_or_deleted(self):
        base = "/admin/delivery/parcel/"
        self.assertEqual(self.client.get(f"{base}{self.parcel.pk}/change/").status_code, 200)
        self.assertEqual(self.client.get(f"{base}add/").status_code, 403)
        self.assertEqual(self.client.post(f"{base}{self.parcel.pk}/change/", {"status": "Delivered"}).status_code, 403)
        self.assertEqual(self.client.post(f"{base}{self.parcel.pk}/delete/", {"post": "yes"}).status_code, 403)
        self.parcel.refresh_from_db()
        self.assertEqual(self.parcel.status, "Registered")

    def test_status_history_cannot_be_changed_or_deleted(self):
        entry = self.parcel.history.first()
        base = f"/admin/delivery/deliveryhistory/{entry.pk}/"
        self.assertEqual(self.client.post(f"{base}change/", {"status": "Failed"}).status_code, 403)
        self.assertEqual(self.client.post(f"{base}delete/", {"post": "yes"}).status_code, 403)
        self.assertTrue(DeliveryHistory.objects.filter(pk=entry.pk).exists())

    def test_seller_cannot_open_the_django_admin(self):
        self.client.force_login(self.seller)
        self.assertEqual(self.client.get("/admin/delivery/parcel/").status_code, 302)


class TestIsolationTests(TestCase):
    def test_test_run_does_not_use_the_real_upload_folder(self):
        self.assertNotEqual(settings.PRIVATE_UPLOAD_ROOT, settings.BASE_DIR / "private_uploads")
