"""Runtime configuration shared by the application routers."""

import os
import time


MAX_BODY_BYTES = 1_000_000
SIGNATURE_TOLERANCE_SECONDS = 300
SERVICE_SLUG = os.environ.get("VIETOPS_TOOL_SLUG", "python-code-converter")
SERVICE_VERSION = "1.0.0"
STARTED_AT = time.time()
