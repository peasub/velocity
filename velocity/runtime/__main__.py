"""``python -m velocity.runtime --mode PAPER``: the one entry point launchd starts (``velocity.runtime.service``)."""

import logging
import sys
import time

from velocity.runtime.service import main

logging.Formatter.converter = time.gmtime  # log times in UTC (ADR-008)
logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                    format="%(asctime)sZ %(levelname)s %(name)s: %(message)s")
sys.exit(main())
