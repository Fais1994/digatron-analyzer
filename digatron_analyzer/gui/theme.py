"""Colours. Series colours follow the variable (never its position), step
shading follows the step type, status colours are reserved for flags."""
from PySide6 import QtGui

SURFACE = "#ffffff"
SURFACE_ALPHA = (255, 255, 255, 210)
TEXT_PRIMARY = "#191919"
TEXT_SECONDARY = "#666666"

# Categorical order (validated colour-blind-safe palette)
SERIES = ["#257de0", "#6a4ce2", "#00b894", "#ee7fac", "#f2a600", "#008a17", "#f47230", "#ec4647"]

# Fixed colour per known variable so a series keeps its colour in every view.
FIXED = {
    "voltage": SERIES[0], "set_voltage": SERIES[1],
    "current": SERIES[0], "set_current": SERIES[1],
    "temp1": SERIES[0], "temp2": SERIES[3], "chamber_temp1": SERIES[2], "chamber_temp2": SERIES[4],
    "dTdt_temp1": SERIES[0], "dTdt_temp2": SERIES[3], "dTdt_chamber_temp1": SERIES[2], "dTdt_chamber_temp2": SERIES[4],
    "ah_calc": SERIES[0], "ah_step_calc": SERIES[1], "ah_total": SERIES[2], "ah_step": SERIES[3],
    "wh_calc": SERIES[0], "wh_step_calc": SERIES[1],
    "power": SERIES[0], "dcir": SERIES[0],
}

# Step shading by type (light tints; text never sits on them in colour)
CATEGORY = {
    "Charge": "#257de0",     # blue
    "Discharge": "#f47230",  # orange
    "Rest": "#9c9c9c",       # neutral grey
    "Interrupt": "#dc3c3d",  # status critical
    "Other": "#6a4ce2",      # violet
}
SHADE_ALPHA = 38

STATUS_CRITICAL = "#dc3c3d"
STATUS_SERIOUS = "#f18a59"
STATUS_WARNING = "#fbb315"
STATUS_GOOD = "#0aac23"


def category_color(cat: str, alpha: int = SHADE_ALPHA) -> QtGui.QColor:
    c = QtGui.QColor(CATEGORY.get(cat, CATEGORY["Other"]))
    c.setAlpha(alpha)
    return c


def series_color(col: str, index: int) -> str:
    return FIXED.get(col, SERIES[index % len(SERIES)])
