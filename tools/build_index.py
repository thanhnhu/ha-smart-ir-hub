"""Rebuild codes/index.json. Run after adding or changing codesets."""

import json

from custom_components.smart_ir_hub import identify, library

index = {}
for platform in library.PLATFORMS:
    index[platform] = {}
    for model in library.models(platform):
        data = library.load(platform, model.code)
        signals = (t for _, t in library.timings_by_label(data))
        index[platform][model.code] = identify.prefixes(signals)
identify.INDEX_FILE.write_text(json.dumps(index, separators=(",", ":")) + "\n", encoding="utf-8")
