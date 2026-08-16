import re

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?<!\d)\+?\d{2,3}[\s.-]?\d{3,5}[\s.-]?\d{3,5}(?!\d)")
EMPLOYEE_ID_RE = re.compile(r"\bEMP[-_]?\d{3,6}\b", re.IGNORECASE)
CUSTOMER_ID_RE = re.compile(r"\bCUST[-_]?\d{3,6}\b", re.IGNORECASE)
PROJECT_CODE_RE = re.compile(r"\bPRJ[-_]?\d{3,6}\b", re.IGNORECASE)
PAN_NUMBER_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
ACCOUNT_NUMBER_RE = re.compile(r"\b\d{9,18}\b")
GSTIN_RE = re.compile(r"\b(?:GSTIN)?\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
INVOICE_RE = re.compile(r"\bINV[-_](?:\d{2,4}[-_])?\d{3,8}\b", re.IGNORECASE)

PATTERNS: list[tuple[str, re.Pattern]] = [
    ("EMAIL", EMAIL_RE),
    ("PHONE", PHONE_RE),
    ("EMPLOYEE_ID", EMPLOYEE_ID_RE),
    ("CUSTOMER_ID", CUSTOMER_ID_RE),
    ("PROJECT_CODE", PROJECT_CODE_RE),
    ("PAN_NUMBER", PAN_NUMBER_RE),
    ("SSN", SSN_RE),
    ("ACCOUNT_NUMBER", ACCOUNT_NUMBER_RE),
    ("GSTIN", GSTIN_RE),
    ("INVOICE", INVOICE_RE),
]
