"""Sources of Catalog Studio's built-in recipes: the starter library and the minimal examples.

This replaces the retired fixture builder CLI (Catalog Studio PDR, phase 4), which wrote ERPNext
Data Import CSVs. Catalog records are now created and edited in Catalog Studio.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
