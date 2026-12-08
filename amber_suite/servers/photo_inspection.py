"""MCP server: photo inspection specialist (standalone).

    python -m amber_suite.servers.photo_inspection
"""
from __future__ import annotations

from ..specialists import photo_inspection as pi
from .common import new_server, safe

INSTRUCTIONS = (
    "Photo inspection specialist for delivered electrical equipment. "
    "Extracts nameplate data from equipment photos and compares against PO/spec. "
    "Pass photos as `path` to .jpg/.png files or as .txt files for text-mode (offline). "
    "Always read handoff.required: critical rating mismatches require a person to hold delivery."
)


def build():
    mcp = new_server("amber-photo-inspection", INSTRUCTIONS)

    @mcp.tool()
    def inspect_equipment_photo(
        photos: list[dict],
        po_description: str | None = None,
        spec_requirement: str | None = None,
        expected_voltage: str | None = None,
        expected_current_a: float | None = None,
        expected_interrupting_ka: float | None = None,
        expected_manufacturer: str | None = None,
    ) -> dict:
        """Compare equipment photos against PO and spec requirements.

        photos: list of {path, name} dicts pointing to .jpg/.png photos or
                .txt files with pre-extracted nameplate text.
        po_description: free-text from the PO line (e.g. "15 kV MV switchgear 2000A")
        spec_requirement: spec clause text for this equipment
        expected_voltage: voltage to check against (e.g. "15 kV")
        expected_current_a: rated current in amperes
        expected_interrupting_ka: interrupting capacity in kA
        expected_manufacturer: approved manufacturer name
        """
        from ..core.schemas import DocRef

        photo_refs = [DocRef(**p) for p in photos]
        inp = pi.PhotoInspectionInput(
            photos=photo_refs,
            po_description=po_description,
            spec_requirement=spec_requirement,
            expected_voltage=expected_voltage,
            expected_current_a=expected_current_a,
            expected_interrupting_ka=expected_interrupting_ka,
            expected_manufacturer=expected_manufacturer,
        )
        return safe(lambda: pi.run(inp))

    return mcp


if __name__ == "__main__":
    build().run()
