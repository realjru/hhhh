#!/usr/bin/env python3
"""Preview or explicitly install Task Trace hooks without altering host trust."""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins/task-trace"))
from harnesses import canonical_harness, payload_format, FORMATS
from harness_config import (MARKER, collector_command, configure, default_config, definitions,  # noqa: F401
                            merge_config)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Preview Task Trace hooks; --apply explicitly merges them into the selected config.")
    parser.add_argument("--harness", type=canonical_harness, required=True)
    parser.add_argument("--format", choices=FORMATS)
    parser.add_argument("--scope", choices=("user", "project", "local"), default="user")
    parser.add_argument("--project-dir", type=Path)
    parser.add_argument("--config", type=Path, help="Explicit JSON configuration path, overriding scope")
    parser.add_argument("--apply", action="store_true", help="Write the merge after backing up an existing configuration")
    args = parser.parse_args(argv)
    try:
        format = payload_format(args.harness, args.format)
        if format in ("generic", "opencode") and args.harness != "opencode":
            if args.apply:
                raise ValueError("Generic input has no assumed host config. Connect the previewed stdin command in your harness.")
            result = {"harness": args.harness, "format": format,
                      "command": collector_command(args.harness, format=format),
                      "note": "Send one canonical JSON event on stdin. See docs/event-protocol.md; no configuration was changed."}
        else:
            path = args.config or default_config(args.harness, args.scope, args.project_dir, format=format)
            result = configure(path, args.harness, apply=args.apply, format=format)
    except (OSError, ValueError) as error:
        parser.exit(1, "Configuration failed: %s\n" % error)
    # Output only our definitions, never unrelated settings or credentials.
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
