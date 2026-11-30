"""Extract three sample datasheets and print one status per field.

Downloads are listed in evals/coffee_machine/sources.md. This script does not
write to Shopware and does not read SHOPWARE_DEMO_PRODUCT_NUMBER.
"""

import os
import sys
from pathlib import Path
from typing import Any

from core.schema import SchemaError, load_category_schema
from extraction.anthropic import AnthropicClient, ExtractionError
from extraction.evidence import assess_fields
from extraction.pipeline import extract_datasheet
from ingest.pdf import IngestError, extract_text

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = REPO_ROOT / "schemas" / "coffee_machine.yaml"
PDF_DIR = REPO_ROOT / "evals" / "coffee_machine" / "pdfs"
SAMPLE_PDFS = (
    PDF_DIR / "siemens_eq500_tp553g07.pdf",
    PDF_DIR / "philips_ep2230.pdf",
    PDF_DIR / "yunio_x90.pdf",
)


def main() -> int:
    _load_env(REPO_ROOT / ".env")
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        print("Missing environment variable: ANTHROPIC_API_KEY", file=sys.stderr)
        return 1
    missing = [path for path in SAMPLE_PDFS if not path.is_file()]
    if missing:
        print("Missing sample PDFs:", file=sys.stderr)
        for path in missing:
            print(f"  {path}", file=sys.stderr)
        print(
            "Download them with the commands in evals/coffee_machine/sources.md.",
            file=sys.stderr,
        )
        return 1

    try:
        schema = load_category_schema(SCHEMA_PATH)
    except SchemaError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    try:
        with AnthropicClient(api_key) as client:
            for pdf_path in SAMPLE_PDFS:
                _extract_one(client, pdf_path, schema)
    except (ExtractionError, IngestError, SchemaError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


def _extract_one(client: AnthropicClient, pdf_path: Path, schema: dict[str, Any]) -> None:
    try:
        result = extract_datasheet(pdf_path, SCHEMA_PATH, client)
        source_text = extract_text(pdf_path)
    except (ExtractionError, IngestError, SchemaError, OSError) as exc:
        raise type(exc)(f"{pdf_path.name}: {exc}") from exc
    assessments = assess_fields(schema, source_text, result.extraction)
    print(pdf_path.name)
    for name, assessment in assessments.items():
        field = getattr(result.extraction, name)
        line = (
            f"{name}: status={assessment.status} "
            f"rounding_flag={assessment.rounding_flag} value={field.value}"
        )
        if assessment.status != "supported":
            line += f" evidence={field.evidence!r}"
        print(line)
    usage = result.usage
    print(f"valid: {schema['category']}")
    print(f"model: {usage.model}")
    print(f"input_tokens: {usage.input_tokens}")
    print(f"output_tokens: {usage.output_tokens}")
    print(f"duration_seconds: {usage.duration_seconds:.3f}")
    print()


def _load_env(path: Path) -> None:
    """Fill missing process environment keys from a local .env file."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        if key and key not in os.environ:
            os.environ[key] = value.strip().strip('"').strip("'")


if __name__ == "__main__":
    raise SystemExit(main())
