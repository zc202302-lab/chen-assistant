"""Authenticated callers provide the same layout as the HTML print page."""
import json
from .component_runtime import render


def recipe_pdf(name, layout):
    data = json.dumps([str(name), layout], ensure_ascii=False).encode()
    return render('recipes', data)
