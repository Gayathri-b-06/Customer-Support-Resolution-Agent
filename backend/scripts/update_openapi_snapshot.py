"""Regenerate the reviewed OpenAPI snapshot after an intentional API change."""

from __future__ import annotations

import json

from tests.openapi_snapshot_support import (
    SNAPSHOT_PATH,
    assert_snapshot_contracts,
    build_openapi_schema,
)


def main() -> None:
    schema = build_openapi_schema()
    assert_snapshot_contracts(schema)
    SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with SNAPSHOT_PATH.open("w", encoding="utf-8", newline="\n") as snapshot_file:
        json.dump(schema, snapshot_file, ensure_ascii=False, indent=2, sort_keys=True)
        snapshot_file.write("\n")
    print(f"Updated OpenAPI snapshot: {SNAPSHOT_PATH.relative_to(SNAPSHOT_PATH.parents[1])}")


if __name__ == "__main__":
    main()
