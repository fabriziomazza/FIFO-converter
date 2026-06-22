# main.py
import os
import glob
from pathlib import Path
import pandas as pd
from .converter_fifo import parse_fifo_file
from .converter_estratto import parse_estratto_file

# --- Percorsi fissi (indipendenti dalla working directory) ---
BASE_DIR = Path(__file__).resolve().parents[1]   # root progetto (cartella che contiene "src")
INPUT_DIR = BASE_DIR / "Input"
OUTPUT_DIR = BASE_DIR / "output"

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

def find_latest(patterns):
    paths = []
    for pat in patterns:
        # Cerca SEMPRE dentro Input\
        paths.extend(glob.glob(str(INPUT_DIR / pat)))
    if not paths:
        return None
    paths.sort(key=os.path.getmtime, reverse=True)
    return paths[0]

def save_with_original_name(input_path: str, df: pd.DataFrame, sheet="Sheet1"):
    base = os.path.basename(input_path)
    name, _ = os.path.splitext(base)
    out_path = OUTPUT_DIR / f"{name}.xlsx"
    with pd.ExcelWriter(out_path, engine="openpyxl") as xw:
        df.to_excel(xw, index=False, sheet_name=sheet)
    print(f"Salvato: {out_path} | righe: {len(df)}")
    return str(out_path)

def run_fifo(debug=False):
    txt = find_latest(["*FIFO*Evaluation*.txt", "*FIFO*.txt", "*fifo*.txt"])
    if not txt:
        print("TXT FIFO non trovato.")
        return
    df = parse_fifo_file(txt, debug=debug)
    save_with_original_name(txt, df, sheet="Sheet1")

def run_estratto(drop_dirty_tail=True):
    txt = find_latest(["*Estratto*.txt", "*estratto*.txt",
                       "*documenti*.txt", "*Documenti*.txt",
                       "*MB51*.txt"])
    if not txt:
        print("TXT Estratto non trovato.")
        return
    df = parse_estratto_file(txt, drop_dirty_tail=drop_dirty_tail)
    save_with_original_name(txt, df, sheet="Sheet1")

if __name__ == "__main__":
    run_fifo(debug=True)
    run_estratto(drop_dirty_tail=True)