# utils.py
import re
import unicodedata
from datetime import datetime
from typing import Optional

# UoM comuni + estensioni
UOMS = {
    "PC","PCE","EA","G","KG","MG","L","ML","M","MM","CM","M2","M3",
    "PZ","UN","PAK","RL","SET"
}

# Caratteri illegali per XML/Excel (eccetto \t \n \r): evitano "ripristino dati"
_ILLEGAL_XML_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F]")

def sanitize_excel(value):
    if isinstance(value, str):
        return _ILLEGAL_XML_RE.sub(" ", value).strip()
    return value

def normalize_spaces(s: str) -> str:
    if s is None: return ""
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("\xa0", " ").replace("\t", " ")
    s = re.sub(r"[ ]+", " ", s)
    return s.strip()

def clean_text(s: str) -> str:
    return normalize_spaces(s)

def eu_to_float(s: Optional[str]) -> Optional[float]:
    """
    EU numeri + 'meno in coda':
      '1.419,35' -> 1419.35
      '716,56-'  -> -716.56
      '52-'      -> -52.0
    """
    if not s: return None
    s = s.strip()
    neg = s.endswith("-")
    if neg: s = s[:-1]
    s = s.replace(".", "").replace(",", ".")
    try:
        v = float(s)
        return -v if neg else v
    except ValueError:
        return None

def parse_posting_date(raw: Optional[str]) -> Optional[str]:
    """'dtd DD.MM.YYYY' o 'DD.MM.YYYY' -> 'DD/MM/YYYY'."""
    if not raw: return None
    raw = raw.strip()
    m = re.search(r"(?:dtd\s*)?(\d{2})\.(\d{2})\.(\d{4})$", raw)
    if not m: return None
    try:
        return datetime.strptime(
            f"{m.group(1)}.{m.group(2)}.{m.group(3)}", "%d.%m.%Y"
        ).strftime("%d/%m/%Y")
    except ValueError:
        return None