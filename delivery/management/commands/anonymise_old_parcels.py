"""P3 Personal Data Protection: anonymise recipient details 12 months after delivery.

Run daily, e.g. with Windows Task Scheduler or cron:
    python manage.py anonymise_old_parcels
    python manage.py anonymise_old_parcels --dry-run
"""
import logging
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Max
from django.utils import timezone

from delivery.models import Parcel, ProofOfDelivery

log = logging.getLogger("security")
ANON = "[anonymised]"


class Command(BaseCommand):
    help = "Anonymise recipient name, phone and address for parcels finished more than the retention period ago."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=settings.PERSONAL_DATA_RETENTION_DAYS)
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, days, dry_run, **options):
        cutoff = timezone.now() - timedelta(days=days)
        parcels = (
            Parcel.objects.filter(status__in=["Delivered", "Failed"])
            .exclude(recipient_name=ANON)
            .annotate(finished_at=Max("history__updated_at"))
            .filter(finished_at__lt=cutoff)
        )
        count = parcels.count()
        if dry_run:
            self.stdout.write(f"{count} parcel(s) would be anonymised.")
            return
        for parcel in parcels:
            parcel.recipient_name = ANON
            parcel.recipient_phone = "-"
            parcel.recipient_address = ANON
            parcel.save(update_fields=["recipient_name", "recipient_phone", "recipient_address"])
            proof = ProofOfDelivery.objects.filter(parcel=parcel).first()
            if proof:
                proof.photo.delete(save=False)
                proof.delete()
        log.info("DATA_RETENTION anonymised=%s cutoff_days=%s", count, days)
        self.stdout.write(self.style.SUCCESS(f"Anonymised {count} parcel(s)."))
