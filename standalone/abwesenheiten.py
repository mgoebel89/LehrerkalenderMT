"""Startdatei des Programms "Abwesenheiten (WebUntis)" (siehe app/standalone.py und standalone/README.md).

Ohne Paket:  python3 standalone/abwesenheiten.py
Als Programm (Windows .exe, macOS, Linux):  pyinstaller standalone/abwesenheiten.spec
"""
import os
import sys

if not getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import standalone  # noqa: E402

if __name__ == "__main__":
    standalone.main()
