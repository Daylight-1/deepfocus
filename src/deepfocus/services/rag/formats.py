import re

MD_SUFFIXES: set[str] = {".md", ".markdown"}
OFFICE_SUFFIXES: set[str] = {".pdf", ".docx", ".pptx"}
SLIDE_SUFFIXES: set[str] = {".pptx"}
SUPPORTED_SUFFIXES: set[str] = MD_SUFFIXES | OFFICE_SUFFIXES

SLIDE_NOISE_RE = re.compile(r"<!--\s*Slide number:.*?-->")
