"""
Tests for buybackprogram.tasks maintenance helpers:
- purge_unused_trackings — removal of old unlinked normal and reverse
  tracking objects (releases reserved reverse buyback stock)
"""

from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from buybackprogram.models import ReverseTracking, ReverseTrackingItem, Tracking
from buybackprogram.tasks import purge_unused_trackings

from .testdata.factories import (
    ContractFactory,
    ReverseTrackingFactory,
    ReverseTrackingItemFactory,
    TrackingFactory,
)
from .testdata.load_eveuniverse import load_eveuniverse

MODULE_PATH = "buybackprogram.tasks"


@patch(MODULE_PATH + ".BUYBACKPROGRAM_UNUSED_TRACKING_PURGE_LIMIT", 48)
class TestPurgeUnusedTrackings(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        load_eveuniverse()

    def test_purges_old_unlinked_reverse_tracking(self):
        tracking = ReverseTrackingFactory(
            contract=None,
            created_at=timezone.now() - timedelta(hours=72),
        )
        ReverseTrackingItemFactory(tracking=tracking)

        purge_unused_trackings()

        self.assertFalse(ReverseTracking.objects.filter(pk=tracking.pk).exists())
        self.assertFalse(
            ReverseTrackingItem.objects.filter(tracking_id=tracking.pk).exists()
        )

    def test_purges_unlinked_reverse_tracking_without_timestamp(self):
        tracking = ReverseTrackingFactory(contract=None, created_at=None)

        purge_unused_trackings()

        self.assertFalse(ReverseTracking.objects.filter(pk=tracking.pk).exists())

    def test_keeps_recent_unlinked_reverse_tracking(self):
        tracking = ReverseTrackingFactory(
            contract=None,
            created_at=timezone.now() - timedelta(hours=1),
        )

        purge_unused_trackings()

        self.assertTrue(ReverseTracking.objects.filter(pk=tracking.pk).exists())

    def test_keeps_old_reverse_tracking_with_contract(self):
        tracking = ReverseTrackingFactory(
            contract=ContractFactory(),
            created_at=timezone.now() - timedelta(hours=72),
        )

        purge_unused_trackings()

        self.assertTrue(ReverseTracking.objects.filter(pk=tracking.pk).exists())

    def test_purges_old_unlinked_normal_tracking(self):
        tracking = TrackingFactory(
            contract=None,
            created_at=timezone.now() - timedelta(hours=72),
        )

        purge_unused_trackings()

        self.assertFalse(Tracking.objects.filter(pk=tracking.pk).exists())

    def test_purges_nothing_when_limit_is_disabled(self):
        tracking = ReverseTrackingFactory(
            contract=None,
            created_at=timezone.now() - timedelta(hours=72),
        )

        with patch(MODULE_PATH + ".BUYBACKPROGRAM_UNUSED_TRACKING_PURGE_LIMIT", 0):
            purge_unused_trackings()

        self.assertTrue(ReverseTracking.objects.filter(pk=tracking.pk).exists())
