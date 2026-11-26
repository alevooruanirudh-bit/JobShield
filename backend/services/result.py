"""The structured result every verification check returns."""

VERIFIED = "VERIFIED"  # Positively confirmed for this one narrow check.
WARNING = "WARNING"  # A suspicious signal was found.
FAILED = "FAILED"  # The check clearly failed.
NOT_CHECKED = "NOT_CHECKED"  # Could not run: timeout, no key, or no input.


def make_result(check, status, details, evidence=None, severity=None):
    """Build {check, status, details, evidence}.

    Severity (low, medium or high) is stored inside evidence so that every
    check keeps exactly the same four top-level keys.
    """
    evidence = dict(evidence or {})
    if severity:
        evidence["severity"] = severity
    return {"check": check, "status": status, "details": details, "evidence": evidence}


def severity_of(result):
    return result["evidence"].get("severity")
