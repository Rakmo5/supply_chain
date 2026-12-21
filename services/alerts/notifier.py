"""Alert payload formatters (Microsoft Teams Adaptive Card & Meta WhatsApp Templates)."""

from __future__ import annotations

import hashlib
import hmac
import os
from typing import Any


def verify_whatsapp_signature(raw_body: bytes, signature_header: str | None) -> bool:
    """Verify Meta X-Hub-Signature-256 HMAC when WHATSAPP_APP_SECRET is configured."""
    secret = os.getenv("WHATSAPP_APP_SECRET", "").strip()
    if not secret:
        return True
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)


def build_teams_adaptive_card(
    plant_code: str,
    reason_code: str,
    run_id: str,
    headline: str,
    deep_link: str,
) -> dict[str, Any]:
    return {
        "type": "message",
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "content": {
                    "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                    "type": "AdaptiveCard",
                    "version": "1.4",
                    "body": [
                        {"type": "TextBlock", "size": "Medium", "weight": "Bolder", "text": f"Plant {plant_code} · {reason_code}"},
                        {"type": "TextBlock", "text": headline, "wrap": True},
                        {"type": "FactSet", "facts": [{"title": "Run ID", "value": run_id}]},
                    ],
                    "actions": [{"type": "Action.OpenUrl", "title": "Open in DockFlow", "url": deep_link}],
                },
            }
        ],
    }


def build_whatsapp_template_payload(
    to_phone: str,
    plant_code: str,
    reason_code: str,
    reference: str,
    run_id: str,
) -> dict[str, Any]:
    return {
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "template",
        "template": {
            "name": "dockflow_exception_alert_v1",
            "language": {"code": "en"},
            "components": [
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": plant_code},
                        {"type": "text", "text": reason_code},
                        {"type": "text", "text": reference},
                        {"type": "text", "text": f"runs/{run_id}/review"},
                    ],
                }
            ],
        },
    }
