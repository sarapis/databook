"""`ProcurementController::agencyBands` is the ONE sanctioned third caller of
each section band builder: the Digital Services tab on an agency profile. The
one-owner tests keep counting the Overview and the page ("exactly two"); this
removes the tab's call from that count, and test_agency_bands.py pins that the
tab calls each builder once and builds nothing itself.
"""


def agency_bands_body(ctrl: str) -> str:
    i = ctrl.index('public static function agencyBands(')
    j = ctrl.index('\n    }\n', i)
    return ctrl[i:j]


def outside_agency_bands(ctrl: str, needle: str) -> int:
    """How many times `needle` appears in the controller OUTSIDE agencyBands."""
    return ctrl.count(needle) - agency_bands_body(ctrl).count(needle)
