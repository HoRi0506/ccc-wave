#!/usr/bin/env python3
"""Install or update the CCC Wave Antigravity plugin under ~/.gemini/config/plugins/ccc-wave."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import stat


PLUGIN_SOURCE = Path(__file__).resolve().parents[1]
REPO_ROOT = PLUGIN_SOURCE.parent
DEFAULT_DEST = Path.home() / ".gemini" / "config" / "plugins" / "ccc-wave"


def install(dest: Path, standalone: bool) -> None:
    dest.mkdir(parents=True, exist_ok=True)

    # Copy static plugin assets & metadata.
    for rel in ("plugin.json", "README.md", "assets/logo.svg", "bin/ccc-wave-mcp"):
        src = PLUGIN_SOURCE / rel
        if not src.exists():
            continue
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)

    launcher = dest / "bin" / "ccc-wave-mcp"
    launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    for folder in ("skills", "rules"):
        src_dir = PLUGIN_SOURCE / folder
        dst_dir = dest / folder
        if dst_dir.exists():
            shutil.rmtree(dst_dir)
        shutil.copytree(src_dir, dst_dir)

    if standalone:
        for folder in ("server",):
            dst_dir = dest / folder
            if dst_dir.exists():
                shutil.rmtree(dst_dir)
            shutil.copytree(PLUGIN_SOURCE / folder, dst_dir)
        dst_wave = dest / "wave"
        if dst_wave.exists():
            shutil.rmtree(dst_wave)
        shutil.copytree(REPO_ROOT / "wave", dst_wave)
        mcp_config = {
            "mcpServers": {
                "wave": {
                    "command": "bash",
                    "args": ["${PLUGIN_ROOT}/bin/ccc-wave-mcp"],
                    "env": {
                        "CCC_WAVE_DATA_DIR": "${PLUGIN_DATA}",
                    },
                }
            }
        }
    else:
        mcp_config = {
            "mcpServers": {
                "wave": {
                    "command": "bash",
                    "args": ["${PLUGIN_ROOT}/bin/ccc-wave-mcp"],
                    "env": {
                        "CCC_WAVE_REPO_ROOT": str(REPO_ROOT),
                        "CCC_WAVE_DATA_DIR": "${PLUGIN_DATA}",
                    },
                }
            }
        }

    (dest / "mcp_config.json").write_text(
        json.dumps(mcp_config, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Installed CCC Wave Antigravity plugin to {dest} (mode={'standalone' if standalone else 'linked-repo'})")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST)
    parser.add_argument(
        "--standalone",
        action="store_true",
        help="Copy server/ and wave/ into the plugin directory instead of pointing to this git repo.",
    )
    args = parser.parse_args()
    install(args.dest.expanduser(), standalone=args.standalone)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
