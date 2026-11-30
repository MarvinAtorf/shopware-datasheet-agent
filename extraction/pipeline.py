"""Run PDF text extraction and validate the model response."""

from pathlib import Path

from pydantic import BaseModel

from core.models import build_extraction_model
from core.schema import load_category_schema
from extraction.anthropic import AnthropicClient
from ingest.pdf import extract_text


def extract_datasheet(
    pdf_path: Path,
    schema_path: Path,
    client: AnthropicClient,
) -> BaseModel:
    """Return a validated extraction for one datasheet and category schema."""
    schema = load_category_schema(schema_path)
    source_text = extract_text(pdf_path)
    model = build_extraction_model(schema)
    return client.extract(schema, source_text, model)
