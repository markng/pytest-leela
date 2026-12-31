import logging

logger = logging.getLogger(__name__)


def emit():
    try:
        raise ValueError("synthetic failure")
    except ValueError:
        logger.exception("Synthetic event %s", 7)
