
from io import BytesIO

from PIL import Image

from django.test import TestCase
from django.contrib.auth.models import User, Group
from django.urls import reverse
from django.core.files.uploadedfile import SimpleUploadedFile

from .models import Parcel, DeliveryHistory, ProofOfDelivery
from .forms import ProofOfDeliveryForm

class RiderSecurityTests(TestCase):

    def setUp(self):
        rider_group, _ = Group.objects.get_or_create(
            name="Rider"
        )

        self.rider1 = User.objects.create_user(
            username="test_rider1",
            password="TestPass123!"
        )

        self.rider2 = User.objects.create_user(
            username="test_rider2",
            password="TestPass123!"
        )

        self.rider1.groups.add(rider_group)
        self.rider2.groups.add(rider_group)

        self.parcel = Parcel.objects.create(
            tracking_number="SECURITY001",
            recipient_name="Test Customer",
            recipient_phone="0123456789",
            recipient_address="Test Address",
            weight=1,
            seller=self.rider2,
            assigned_rider=self.rider2,
            status="Assigned"
        )

    # TEST 1: Rider cannot update another rider's parcel
    def test_rider_cannot_update_other_rider_parcel(self):
        self.client.force_login(self.rider1)

        response = self.client.post(
            reverse(
                "update_delivery_status",
                args=[self.parcel.id]
            ),
            {"status": "Out for Delivery"}
        )

        self.parcel.refresh_from_db()

        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.parcel.status, "Assigned")

        self.assertFalse(
            DeliveryHistory.objects.filter(
                parcel=self.parcel
            ).exists()
        )

    def test_rider_cannot_skip_delivery_status(self):
        self.client.force_login(self.rider2)

        response = self.client.post(
            reverse(
                "update_delivery_status",
                args=[self.parcel.id]
            ),
            {"status": "Delivered"}
        )

        self.parcel.refresh_from_db()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.parcel.status, "Assigned")

        self.assertFalse(
            DeliveryHistory.objects.filter(
                parcel=self.parcel,
                status="Delivered"
            ).exists()
        )

    # TEST 3: Rider cannot upload proof twice
    def test_rider_cannot_upload_proof_twice(self):
        self.parcel.status = "Delivered"
        self.parcel.save(update_fields=["status"])

        ProofOfDelivery.objects.create(
            parcel=self.parcel,
            uploaded_by=self.rider2
        )

        self.client.force_login(self.rider2)

        response = self.client.post(
            reverse(
                "upload_delivery_proof",
                args=[self.parcel.id]
            ),
            {
                "photo": SimpleUploadedFile(
                    "test.txt",
                    b"not a real image",
                    content_type="text/plain"
                )
            }
        )

        self.parcel.refresh_from_db()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.parcel.status, "Delivered")
        self.assertEqual(
            ProofOfDelivery.objects.filter(
                parcel=self.parcel
            ).count(),
            1
        )

    
    # TEST 4: Reject duplicate proof with a valid PNG
    def test_duplicate_proof_with_valid_image(self):
        self.parcel.status = "Delivered"
        self.parcel.save(update_fields=["status"])

        ProofOfDelivery.objects.create(
            parcel=self.parcel,
            uploaded_by=self.rider2
        )

        # Generate a valid PNG image
        image_buffer = BytesIO()

        image = Image.new("RGB", (20, 20), color="white")
        image.save(image_buffer, format="PNG")

        png_data = image_buffer.getvalue()

        # First image: validate the form
        validation_photo = SimpleUploadedFile(
            "validation.png",
            png_data,
            content_type="image/png"
        )

        validation_form = ProofOfDeliveryForm(
            files={"photo": validation_photo}
        )

        self.assertTrue(
            validation_form.is_valid(),
            validation_form.errors
        )

        # Second image: test duplicate upload
        photo = SimpleUploadedFile(
            "test.png",
            png_data,
            content_type="image/png"
        )

        self.client.force_login(self.rider2)

        response = self.client.post(
            reverse(
                "upload_delivery_proof",
                args=[self.parcel.id]
            ),
            {"photo": photo}
        )

        self.parcel.refresh_from_db()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.parcel.status, "Delivered")

        # Only one proof should exist
        self.assertEqual(
            ProofOfDelivery.objects.filter(
                parcel=self.parcel
            ).count(),
            1
        )

        # No new delivery history should be created
        self.assertFalse(
            DeliveryHistory.objects.filter(
                parcel=self.parcel,
                status="Delivered"
            ).exists()
        )
