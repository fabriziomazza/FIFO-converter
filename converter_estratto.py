# converter_estratto.py
import re
import pandas as pd
from typing import List, Dict, Optional
from .utils import clean_text, eu_to_float, parse_posting_date, sanitize_excel  # <-- importa sanitize_excel

def _norm_header(h: str) -> str:
    h = (h or "").strip()
    h = h.replace(".", "").replace("/", " ").replace("-", " ")
    h = re.sub(r"\s+", "", h.lower())
    return h

def _split_pipe(line: str) -> List[str]:
    # Manteniamo i vuoti per allineare le colonne
    return [p.strip() for p in line.rstrip("\n").split("|")]

def _is_separator(line: str) -> bool:
    s = line.strip()
    return (not s) or set(s) <= {"-", "=", " "}

def _parse_headers(line: str) -> Dict[str, int]:
    raw_cols = _split_pipe(line)
    idx = {}
    for i, col in enumerate(raw_cols):
        idx[_norm_header(col)] = i
    return idx

def _get(row: List[str], idx: Dict[str, int], *keys: str) -> Optional[str]:
    for k in keys:
        k2 = _norm_header(k)
        if k2 in idx:
            j = idx[k2]
            if 0 <= j < len(row):
                val = row[j].strip()
                return val if val != "" else None
    return None

# --- Sinonimi header (copertura ampia SAP/MB51 IT/EN/abbr) ---
HDR = {
    # meta e descrizioni
    "Description":       ["Description","Material Description","Descrizione","Text","Short Text","Descr.breve"],
    "ShText":            ["Sh. Text","Short Text","ShText","ShText."],
    "Type":              ["Receipt Type","Type","Tipo doc.","Doc. category","Document Type"],
    "MvT":               ["Movement Type","MvT","Movement","Movem. type","Tipo mov.","MovementType"],

    # numeri documento
    "DocumentNo":        ["Document No","Document No.","Doc No","Document","Material Document","Mat. Doc.","DocNumber"],
    "Itm":               ["Item","Itm","Mat. Doc. Item","Doc. item"],
    "Order":             ["Order","PO No","Purch. Order","Ordine","Acquisto"],
    "POItem":            ["PO Item","Order Item","Pos. ordine"],
    "PostingDate":       ["Date","Posting Date","Pstng Date","Data registraz.","PostingDt"],

    # anagrafiche
    "Supplier":          ["Vendor","Supplier","Fornitore"],
    "ValCl":             ["ValCl","Valuation Class","Classe val."],
    "MaterialNo":        ["Material No","Material No.","Mat. No.","Material","Cod. materiale","Material Code"],

    "LVaL":              ["LVaL","Local Val."],

    # € valore/valuta
    "ReceiptValue": [
        "Receipt value","Receipt Value","Value",
        "Amount in LC","Amount LC","Amount (LC)","Value in LC","Valore",
        "Amount","Importo","Valore in valuta locale"
    ],
    "Currency":          ["Currency","Curr.","Crcy","Local Currency","Loc. curr.","Valuta","Currency Key"],

    # quantità
    "QtyReceived":       ["Qty received","Quantity","Qty","Qty in UnE","Quantity in UnE","Menge","Q.tà","Base Qty","Base Quantity"],
    "UoM":               ["BUn","UoM","Base Unit","Unit","UM","Unità di misura"],
}

OUT_COLS = [
    "Description","ShText","Type","MvT","DocumentNo","Itm","Order","Item",
    "PostingDate","Supplier","ValCl","Material","MaterialDescription","LVaL",
    "ReceiptValue","Currency","QtyReceived","UoM"
]

def parse_estratto_file(txt_path: str, drop_dirty_tail: bool = True) -> pd.DataFrame:
    # Lettura robusta
    with open(txt_path, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.readlines()

    # 1) Trova l'header a pipe
    header_idx = None
    idxmap: Dict[str, int] = {}

    for i, ln in enumerate(lines):
        if "|" not in ln or _is_separator(ln):
            continue
        parts = _split_pipe(ln)
        keys = [_norm_header(p) for p in parts]
        if any(k in keys for k in (
            _norm_header("Document No"),
            _norm_header("Posting Date"),
            _norm_header("Material"),
            _norm_header("Receipt value"),
            _norm_header("Qty received"),
        )):
            header_idx = i
            idxmap = _parse_headers(ln)
            break

    if header_idx is None:
        return pd.DataFrame(columns=OUT_COLS)

    # 2) Parse righe dati
    rows: List[Dict] = []

    for ln in lines[header_idx + 1 :]:
        if _is_separator(ln) or "|" not in ln:
            continue
        parts = _split_pipe(ln)

        def G(*names): return _get(parts, idxmap, *names)

        description        = G(*HDR["Description"])
        sh_text            = G(*HDR["ShText"])
        type_              = G(*HDR["Type"])
        mvt                = G(*HDR["MvT"])
        document_no        = G(*HDR["DocumentNo"])
        itm_doc            = G(*HDR["Itm"])
        order_no           = G(*HDR["Order"])
        po_item            = G(*HDR["POItem"])
        posting_date_raw   = G(*HDR["PostingDate"])
        supplier           = G(*HDR["Supplier"])
        valcl              = G(*HDR["ValCl"])
        material_no        = G(*HDR["MaterialNo"])
        material_desc      = description
        lval               = G(*HDR["LVaL"])
        receipt_value_raw  = G(*HDR["ReceiptValue"])
        currency           = G(*HDR["Currency"])
        qty_received_raw   = G(*HDR["QtyReceived"])
        uom                = G(*HDR["UoM"])

        # --- Normalizzazioni/patch ---
        receipt_value = eu_to_float(receipt_value_raw) if receipt_value_raw else None
        qty_received  = eu_to_float(qty_received_raw)  if qty_received_raw  else None
        if posting_date_raw:
            posting_date = parse_posting_date(posting_date_raw) or posting_date_raw.replace(".", "/").strip()
        else:
            posting_date = None

        if not currency:
            currency = "EUR"  # default coerente con i tuoi file

        row = {
            "Description":            description,
            "ShText":                 sh_text,
            "Type":                   type_,
            "MvT":                    mvt,
            "DocumentNo":             document_no,
            "Itm":                    itm_doc,
            "Order":                  order_no,
            "Item":                   po_item,
            "PostingDate":            posting_date,
            "Supplier":               supplier,
            "ValCl":                  valcl,
            "Material":               material_no,
            "MaterialDescription":    material_desc,
            "LVaL":                   lval,
            "ReceiptValue":           receipt_value,
            "Currency":               currency,
            "QtyReceived":            qty_received,
            "UoM":                    uom,
        }

        # Sanitizzazione preventiva per Excel (evita "ripristino dati")
        for k, v in row.items():
            row[k] = sanitize_excel(v)

        if any(v not in (None, "", []) for v in row.values()):
            rows.append(row)

    df = pd.DataFrame(rows, columns=OUT_COLS)

    # Cast numerici
    for c in ("ReceiptValue", "QtyReceived"):
        df[c] = pd.to_numeric(df[c], errors="coerce")

    # --- Pulizia opzionale tail "sporco" ---
    if drop_dirty_tail and not df.empty:
        # 1) Drop righe senza Doc e Date (rumore)
        df = df[~(df["DocumentNo"].isna() & df["PostingDate"].isna())]

        # 2) Tieni solo WE/Receipt/Recpt *se* riduce rumore senza svuotare (fix warning: gruppi non catturanti)
        if "MvT" in df.columns and "Type" in df.columns:
            keep_mvt  = df["MvT"].astype(str).str.fullmatch(r"(?:101|102)")
            keep_type = df["Type"].fillna("").str.contains(r"(?:WE|Receipt|Rcpt)", case=False, regex=True)  # <-- niente warning
            mask_keep = keep_mvt | keep_type
            if mask_keep.any() and mask_keep.sum() > 0.3 * len(df):
                df = df[mask_keep]

        df = df.reset_index(drop=True)

    # Sanitizza in blocco eventuali colonne object residue
    obj_cols = df.select_dtypes(include=["object"]).columns
    for c in obj_cols:
        df[c] = df[c].map(sanitize_excel)

    return df