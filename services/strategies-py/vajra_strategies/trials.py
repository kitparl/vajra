"""Periods of the trials on new days, shared by the service that runs one and the lab that judges it."""

from datetime import UTC, datetime

MOMENTUM_TRIAL = (datetime(2026, 12, 25, tzinfo=UTC), datetime(2027, 6, 25, tzinfo=UTC))  # end not included (0053)
