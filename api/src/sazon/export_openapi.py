"""Write the API's OpenAPI schema to a file, for generating the web app's TypeScript types.

Usage: ``python -m sazon.export_openapi <output.json>`` (see the root ``gen:api-types`` script).
"""

import json
import sys
from pathlib import Path

from sazon.main import create_app


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("usage: python -m sazon.export_openapi <output.json>")
    schema = create_app().openapi()
    Path(sys.argv[1]).write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
