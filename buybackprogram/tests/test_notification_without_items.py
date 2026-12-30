"""
EVE University fix: messages about completed or rejected contracts have no
"contract_items". They must be sent without a description instead of crashing.
"""

import datetime as dt
from unittest.mock import Mock, patch

from django.test import SimpleTestCase

from buybackprogram import notification


class TestNotificationWithoutContractItems(SimpleTestCase):
    def setUp(self):
        self.message = {
            "contract": Mock(
                date_issued=dt.datetime(2026, 1, 1),
                location_name="Jita",
                volume=10,
                price=1000,
            ),
            "tracking": Mock(tracking_number="aa-bbp-1-TEST"),
            "title": "Contract completed",
            "color": 0x5BC0DE,
            "assigned_from": "Seller",
            "assigned_to": "Buyer",
            "notes": "None",
        }

    @patch("buybackprogram.notification.requests.post")
    def test_channel_message(self, post):
        notification.send_message_to_discord_channel(
            "https://discord.invalid/webhook", self.message
        )

        self.assertEqual(post.call_args[1]["json"]["embeds"][0]["description"], "")

    @patch("aadiscordbot.tasks.send_message")
    @patch(
        "buybackprogram.notification.allianceauth_discordbot_active", return_value=True
    )
    def test_direct_message(self, _, send_message):
        notification.send_aa_discordbot_notification(1, self.message)

        send_message.assert_called_once()
        self.assertFalse(send_message.call_args[1]["embed"].description)
