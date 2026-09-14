from pathlib import Path

from fastapi.templating import Jinja2Templates

from app.card_types import RELATION_SUGGESTIONS
from app.models import FieldKind

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"

templates = Jinja2Templates(directory=str(TEMPLATE_DIR))
templates.env.globals["FieldKind"] = FieldKind
templates.env.globals["RELATION_SUGGESTIONS"] = RELATION_SUGGESTIONS
