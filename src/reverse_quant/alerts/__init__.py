"""Alert channels: stdout + JSON-lines file reference impls; Slack/email stubs."""

from reverse_quant.alerts.base import AlertChannel, AlertPayload, payload_from_enrichment
from reverse_quant.alerts.email_channel import EmailChannel
from reverse_quant.alerts.file_channel import FileChannel
from reverse_quant.alerts.slack_channel import SlackChannel
from reverse_quant.alerts.stdout_channel import StdoutChannel
from reverse_quant.alerts.webhook_channel import WebhookChannel

__all__ = [
    "AlertChannel",
    "AlertPayload",
    "EmailChannel",
    "FileChannel",
    "SlackChannel",
    "StdoutChannel",
    "WebhookChannel",
    "payload_from_enrichment",
]
