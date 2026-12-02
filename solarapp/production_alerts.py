import logging
from statistics import median

from django.utils import timezone

from notifications.models import Notification
from .models import ProductionAlertState, ProductionData

logger = logging.getLogger(__name__)

BASELINE_READINGS = 10
MINIMUM_BASELINE_READINGS = 6
LOW_PRODUCTION_RATIO = 0.70
RECOVERY_RATIO = 0.80
CONSECUTIVE_READINGS_REQUIRED = 3


def evaluate_production_alert(device, reading):
    """Create a private notification for sustained drops, with hysteresis for recovery."""
    try:
        state, _ = ProductionAlertState.objects.get_or_create(device=device)
        history = list(
            ProductionData.objects.filter(device=device)
            .exclude(pk=reading.pk)
            .order_by("-timestamp")
            .values_list("production", flat=True)[:BASELINE_READINGS]
        )

        if state.is_active:
            if reading.production >= state.baseline_production * RECOVERY_RATIO:
                state.recovery_readings += 1
            else:
                state.recovery_readings = 0

            if state.recovery_readings >= CONSECUTIVE_READINGS_REQUIRED:
                Notification.objects.create(
                    user=device.user,
                    title="Solar production is back to normal",
                    content=(
                        f"Production from {device.name} has returned near its recent baseline for "
                        f"{CONSECUTIVE_READINGS_REQUIRED} readings. Keep monitoring it during daylight."
                    ),
                    source=f"Solar production · device {device.pk}",
                    published_at=timezone.now(),
                )
                state.is_active = False
                state.low_readings = 0
                state.recovery_readings = 0
                state.baseline_production = median([reading.production, *history]) if history else reading.production
            state.save()
            return

        if len(history) < MINIMUM_BASELINE_READINGS:
            state.low_readings = 0
            state.save()
            return

        baseline = float(median(history))
        if baseline <= 0:
            state.low_readings = 0
            state.baseline_production = 0
            state.save()
            return

        state.baseline_production = baseline
        if reading.production <= baseline * LOW_PRODUCTION_RATIO:
            state.low_readings += 1
        else:
            state.low_readings = 0

        if state.low_readings >= CONSECUTIVE_READINGS_REQUIRED:
            drop_percent = round((1 - reading.production / baseline) * 100)
            Notification.objects.create(
                user=device.user,
                title="Solar production is below normal",
                content=(
                    f"{device.name} has stayed about {drop_percent}% below its recent baseline "
                    f"for {CONSECUTIVE_READINGS_REQUIRED} readings. Possible causes include dust, "
                    "shading, cloudy weather, an inverter issue, or a monitoring problem. Compare "
                    "readings during similar daylight and check the inverter. Do not climb onto the "
                    "roof; arrange a qualified inspection if the drop continues."
                ),
                source=f"Solar production · device {device.pk}",
                published_at=timezone.now(),
            )
            state.is_active = True
            state.recovery_readings = 0

        state.save()
    except Exception:
        # A monitoring failure must not reject a valid inverter reading.
        logger.exception("Could not evaluate solar production drop for device %s", device.pk)
