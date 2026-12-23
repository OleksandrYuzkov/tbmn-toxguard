"""Спільні налаштування ML-конвеєра."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "processed"
ARTIFACTS = ROOT / "ml" / "artifacts"
REPORTS = ROOT / "ml" / "reports"
FIGURES = REPORTS / "figures"

SEED = 42
LABELS = ["toxic", "severe_toxic", "obscene", "threat", "insult", "identity_hate"]
VAL_SIZE = 0.1
MAX_LEN = 128
BERT_NAME = "distilbert-base-uncased"

for d in (PROCESSED, ARTIFACTS, REPORTS, FIGURES):
    d.mkdir(parents=True, exist_ok=True)
