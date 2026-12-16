"""NOTIFICATIONS domain models.

In-app notification rows — re-exported from platform domain.
§166: NotificationPreference — per-user channel preferences + quiet hours.
"""

from __future__ import annotations

import app.core.model_registry  # noqa: F401 - registers FK targets (customers et al.)
from app.modules.platform.models import Notification, NotificationPreference

__all__ = ["Notification", "NotificationPreference"]
