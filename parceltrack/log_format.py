"""Formatter for security.log and error.log (Policy P5).

Every line starts with the local date and time, so the log can answer "who did what, and when".
In security.log each event is forced onto one line: control characters in user input (for example
a line break typed into the username box) are escaped, so nobody can forge a log entry.
"""
import copy
import logging
import re
from datetime import datetime

from django.utils import timezone

CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


class TimestampFormatter(logging.Formatter):
    def formatTime(self, record, datefmt=None):
        moment = datetime.fromtimestamp(record.created, timezone.get_default_timezone())
        return moment.isoformat(sep=" ", timespec="seconds")


class SecurityFormatter(TimestampFormatter):
    def format(self, record):
        record = copy.copy(record)
        # Stack traces belong in error.log only.
        record.exc_info = record.exc_text = record.stack_info = None
        return CONTROL_CHARS.sub(lambda m: f"\\x{ord(m.group()):02x}", super().format(record))
