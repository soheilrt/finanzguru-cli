"""Static configuration extracted from the Finanzguru Android app (2.170.16)."""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "finanzguru"
APP_VERSION = "0.7.2"

API_BASE = "https://api1.finanzguru.de"
AUTH_URL = f"{API_BASE}/auth"
BAC_URL = f"{API_BASE}/bac/v4"
BAI_URL = f"{API_BASE}/bai/v4"

OAUTH_CLIENTS = {
    "financeguru-app-prod": "29fb785b-aeb3-47b2-82ce-3b53082802e1",
    "financeguru-app-login": "2db90638-3b7a-465c-97e8-3a86a5e4ea9d",
    "financeguru-app-device-code": "D1934157-6B1C-4429-9FFE-811290A2F73C",
    "financeguru-split-app": "c16ada52-4278-4179-ac15-8c475077ad49",
}
LOGIN_CLIENT_ID = "financeguru-app-login"
LOGIN_CLIENT_SECRET = OAUTH_CLIENTS[LOGIN_CLIENT_ID]
PROD_CLIENT_ID = "financeguru-app-prod"

DEVICE_ID_SALT = "UxeYQ9@zGx32m2JvoqUpBj7*qmY$3d"
USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
)

DEFAULT_STATE = Path.home() / ".config" / "finanzguru" / "state.json"
DEFAULT_CACHE = Path.home() / ".cache" / "finanzguru"
DEFAULT_CACHE_TTL = float(os.environ.get("FINANZGURU_CACHE_TTL", "1800"))

CONSENT_ERROR_STATUSES = {
    "CONSENT_REQUEST_NOT_FOUND",
    "ERROR",
    "CONSENT_REQUEST_ERROR",
    "INVALID_CREDENTIALS",
    "BANK_NOT_SUPPORTED",
    "BANK_DISABLED",
    "BANK_NOT_FOUND",
}
SYNC_TERMINAL_STATUSES = {"OK", "ERROR", "FAILED", "CANCELLED", "CANCELED", "ABORTED"}

TAG_COLORS = [
    "BLUE", "GREEN", "MINT", "ORANGE", "PURPLE",
    "RED", "YELLOW", "PINK", "GRAY", "TEAL",
]
EFFECTIVE_FEEDBACKS = [
    "EFFECTIVE",
    "EFFECTIVE_ASSUMPTION",
    "NOT_EFFECTIVE_ANYMORE",
    "NOT_EFFECTIVE_INCORRECTLY_RECOGNIZED",
    "NOT_EFFECTIVE_OTHER_REASON",
]
CONTRACT_ADD_ACTIONS = [
    "USER_MERGE_CONTRACT",
    "USER_MODIFY_PATTERN",
    "USER_BOOKING_BELONGS_TO_BG",
    "USER_RESET_AND_ADD_CONTRACT",
]
