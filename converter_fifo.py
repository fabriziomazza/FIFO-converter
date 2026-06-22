# converter_fifo.py — FIFO Evaluation (PIPE parser)
import re
import pandas as pd
from typing import List, Tuple, Optional, Dict
from .utils import (
    clean_text, normalize_spaces, eu_to_float, parse_posting_date,
    sanitize_excel, UOMS
)

ROW_RE = re.compile(r"^\|\s*\d{3,5}\s+\S+.*\|\s*$")  # riga dati tra '| ... |'

def _strip_lines(lines: List[str]) -> List[str]:
    out = []
    for ln in lines:
        s = normalize_spaces(ln.rstrip("\n").replace("\r", ""))
        if not s: continue
        if set(s) <= {"-", " "}:
            continue  # separator line
        out.append(s)
    return out

def _between_pipes(line: str) -> str:
    # Rimuove le barre verticali esterne
    s = line.strip()
    if s.startswith("|"): s = s[1:]
    if s.endswith("|"): s = s[:-1]
    return clean_text(s.strip())

def _take_tail(regex: str, s: str) -> Tuple[str, Optional[re.Match]]:
    m = re.search(regex, s)
    if not m: return s, None
    head = s[:m.start()].rstrip()
    return head, m

def _grab_tail_block(s: str) -> Tuple[Dict, str]:
    """
    Estrae coda in questo ordine (da destra):
      PostingDate (dtd dd.mm.yyyy)
      Item (numero)
      Year (4cifre)
      Document (>=6 cifre)
      Price2 / Per2   [opzionale]
      DeltaPercent%   (ultimo %)
      '=' + DeltaValue (numero immediatamente a sinistra)
      NetValue
    Ritorna (dict_estratti, resto_senza_coda)
    """
    info = {}

    # 1) Data (dtd DD.MM.YYYY)
    s, m = _take_tail(r"\bdtd\s+\d{2}\.\d{2}\.\d{4}\s*$", s)
    if m:
        info["PostingDate"] = parse_posting_date(m.group(0))
    else:
        # fallback: data semplice senza 'dtd'
        s, m2 = _take_tail(r"\b\d{2}\.\d{2}\.\d{4}\s*$", s)
        info["PostingDate"] = parse_posting_date(m2.group(0)) if m2 else None

    # 2) Item
    s, m = _take_tail(r"\b(\d+)\s*$", s)
    info["Item"] = m.group(1) if m else None

    # 3) Year (4 cifre)
    s, m = _take_tail(r"\b(\d{4})\s*$", s)
    info["Year"] = m.group(1) if m else None

    # 4) Document (>=6..10 cifre)
    s, m = _take_tail(r"\b(\d{6,})\s*$", s)
    info["Document"] = m.group(1) if m else None

    # 5) Price2 / Per2  (opzionale; lo ignoriamo nell'output ma va tolto)
    s, m = _take_tail(r"([\d\.\,]+)\s*/\s*([\d\.\,]*)\s*$", s)
    # (volendo potremmo salvarli in PriceTo/PerTo)

    # 6) DeltaPercent  (ultimo “%” della riga)
    #    troviamo l'ULTIMO % e il valore subito a sinistra dell'uguale
    m_pct = None
    for mm in re.finditer(r"([\d\.\,]+-?)\s*%\s*$", s):
        m_pct = mm
    if m_pct:
        info["DeltaPercent"] = clean_text(m_pct.group(0).strip())
        # a sinistra deve esserci '=' e un numero EU
        left = s[:m_pct.start()].rstrip()
        m_eq = re.search(r"([\-]?\s*)?=\s*$", left)  # trova '=' a fine
        if not m_eq:
            # Se '=' non è immediato, ammettiamo spazi: cerca ' = ' più ampio
            m_eq = re.search(r"=\s*$", left)
        # numero EU prima di '='
        if m_eq:
            left2 = left[:m_eq.start()].rstrip()
            m_val = None
            for mm in re.finditer(r"[\d\.\,]+-?", left2): m_val = mm
            info["DeltaValue"] = eu_to_float(m_val.group(0)) if m_val else None
            # rimuovi (DeltaValue = DeltaPercent%) dal fondo
            s = left2[:m_val.start()].rstrip() if m_val else left2
        else:
            # non trovato '=', prova a prendere ultimo numero prima di % come DeltaValue
            left2 = left
            m_val = None
            for mm in re.finditer(r"[\d\.\,]+-?", left2): m_val = mm
            info["DeltaValue"] = eu_to_float(m_val.group(0)) if m_val else None
            s = left2[:m_val.start()].rstrip() if m_val else left2

    # 7) NetValue (ultimo numero EU rimasto)
    m_nv = None
    for mm in re.finditer(r"[\d\.\,]+-?", s): m_nv = mm
    if m_nv:
        info["NetValue"] = eu_to_float(m_nv.group(0))
        s = s[:m_nv.start()].rstrip()

    return info, s

def _grab_price_per_gross_total(s: str) -> Tuple[Dict, str]:
    """
    Sul 'resto' estrai:
      Price / Per    (ultimo pattern 'x / y')
      GrossValue     (numero EU prima del Price/Per)
      Currency EUR
      TotalValue     (numero EU prima di EUR)
    Ritorna (dict, resto_sinistro)
    """
    info = {"Currency": "EUR"}  # default

    # Price / Per (ULTIMO match nel resto)
    m_pp = None
    for mm in re.finditer(r"([\d\.\,]+)\s*/\s*([\d\.\,]+)", s): m_pp = mm
    if m_pp:
        price = eu_to_float(m_pp.group(1))
        per_  = eu_to_float(m_pp.group(2))
        info["Price"], info["Per"] = price, per_
        left = s[:m_pp.start()].rstrip()
    else:
        left = s

    # GrossValue = ultimo numero EU prima del blocco Price/Per
    m_gv = None
    for mm in re.finditer(r"[\d\.\,]+-?", left): m_gv = mm
    if m_gv:
        info["GrossValue"] = eu_to_float(m_gv.group(0))
        left = left[:m_gv.start()].rstrip()

    # Currency (EUR) + TotalValue (numero EU prima di EUR)
    m_eur = None
    for mm in re.finditer(r"\bEUR\b", left): m_eur = mm
    if m_eur:
        info["Currency"] = "EUR"
        left2 = left[:m_eur.start()].rstrip()
        m_tv = None
        for mm in re.finditer(r"[\d\.\,]+-?", left2): m_tv = mm
        if m_tv:
            info["TotalValue"] = eu_to_float(m_tv.group(0))
            left = left2[:m_tv.start()].rstrip()
        else:
            left = left2
    # se non trovata EUR lasciamo default 'EUR' e TotalValue potrà mancare

    return info, left

def _grab_left_plant_material_desc_qty_uom(s: str) -> Dict:
    """
    Dal blocco sinistro ricava:
      Plant (4 cifre), Material (token), MaterialDescription (fino a qty/uom),
      TotalStock, UoM
    """
    info = {}
    # 1) Plant + Material
    m0 = re.match(r"^\s*(\d{3,5})\s+(\S+)\s+(.*)$", s)
    if not m0:
        return info  # riga anomala (verrà filtrata a valle)
    plant, material, rest = m0.group(1), m0.group(2), m0.group(3)

    # 2) MaterialDescription + TotalStock + UoM (prima occorrenza di 'EU number + UOM')
    toks = re.split(r"\s+", rest.strip())
    qty = uom = None
    desc_tokens = []
    found = False
    for i in range(len(toks) - 1):
        t_num, t_uom = toks[i], toks[i+1]
        if re.fullmatch(r"[\d\.\,]+-?", t_num) and t_uom.upper() in UOMS:
            qty = eu_to_float(t_num)
            uom = t_uom.upper()
            desc_tokens = toks[:i]
            found = True
            break
    if not found:
        desc = rest.strip()
    else:
        desc = " ".join(desc_tokens).strip()

    info.update({
        "Plant": plant,
        "Material": material,
        "MaterialDescription": clean_text(desc),
        "TotalStock": qty,
        "UoM": uom
    })
    return info

def parse_fifo_file(txt_path: str, debug: bool=False) -> pd.DataFrame:
    # Lettura robusta
    try:
        with open(txt_path, "r", encoding="utf-8", errors="strict") as f:
            lines = f.readlines()
    except UnicodeDecodeError:
        with open(txt_path, "r", encoding="latin-1", errors="ignore") as f:
            lines = f.readlines()

    lines = _strip_lines(lines)

    rows: List[Dict] = []
    for ln in lines:
        if not ROW_RE.match(ln):
            continue  # salta header o righe non dati
        content = _between_pipes(ln)

        # --- 1) Coda: Date/Item/Year/Doc + Delta + NetValue
        tail_info, left1 = _grab_tail_block(content)

        # --- 2) Blocchi centro-destra: Price/Per, Gross, EUR, Total
        mid_info, left2 = _grab_price_per_gross_total(left1)

        # --- 3) Parte sinistra: Plant, Material, Descr., Qty, UoM
        left_info = _grab_left_plant_material_desc_qty_uom(left2)

        # --- 4) Completamenti coerenti (riempi le colonne mancanti)
        # NetValue = TotalValue + DeltaValue (se entrambi presenti), altrimenti TotalValue
        net = tail_info.get("NetValue")
        if net is None:
            tv  = mid_info.get("TotalValue")
            dv  = tail_info.get("DeltaValue")
            if tv is not None and dv is not None:
                net = round(tv + dv, 2)
            else:
                net = tv

        row = {
            "Plant":                left_info.get("Plant"),
            "Material":             left_info.get("Material"),
            "MaterialDescription":  left_info.get("MaterialDescription"),
            "TotalStock":           left_info.get("TotalStock"),
            "UoM":                  left_info.get("UoM"),

            "TotalValue":           mid_info.get("TotalValue"),
            "Currency":             mid_info.get("Currency") or "EUR",
            "GrossValue":           mid_info.get("GrossValue"),

            "Price":                mid_info.get("Price"),
            "Per":                  mid_info.get("Per"),

            "NetValue":             net,
            "DeltaValue":           tail_info.get("DeltaValue"),
            "DeltaPercent":         tail_info.get("DeltaPercent"),

            "Document":             tail_info.get("Document"),
            "Year":                 tail_info.get("Year"),
            "Item":                 tail_info.get("Item"),
            "PostingDate":          tail_info.get("PostingDate"),
        }

        # Sanitizzazione anti-"ripristino dati" Excel
        for k, v in row.items():
            row[k] = sanitize_excel(v)

        # tieni solo righe con Plant+Material (evita eventuali scarti)
        if row["Plant"] and row["Material"]:
            rows.append(row)

    cols = [
        "Plant","Material","MaterialDescription","TotalStock","UoM",
        "TotalValue","Currency","GrossValue","Price","Per","NetValue",
        "DeltaValue","DeltaPercent","Document","Year","Item","PostingDate"
    ]
    df = pd.DataFrame(rows, columns=cols)

    # Cast numerici
    for c in ["TotalStock","TotalValue","GrossValue","Price","Per","NetValue","DeltaValue"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")

    # Descrizione pulita
    if "MaterialDescription" in df.columns:
        df["MaterialDescription"] = (
            df["MaterialDescription"].astype(str)
            .str.replace(r"\s+", " ", regex=True)
            .str.strip()
        )

    if debug:
        print(f"[FIFO PIPE] Parsed: {len(df)} righe")

    return df