"""Il pack su cui girano i test che leggono una wiki vera.

E' `packs/esempio/`, che sta in questo repository: un test del motore non
deve dipendere dalla wiki di un chatbot, e chi clona solo il motore deve
poterli far passare. La qualita' di un pack la dice il suo banco.
"""
from pathlib import Path

PACK = Path(__file__).resolve().parents[2] / "packs" / "esempio"
