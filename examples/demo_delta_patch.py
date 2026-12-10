"""
@file examples/demo_delta_patch.py
@brief Demonstration of standalone BIG4 delta patch generation to memory and disk.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

from lotm import big


def on_patch_progress(report: big.ProgressReport) -> bool:
    """Demonstrates byte-level telemetry during patch generation."""
    percent = (
        (report.total_bytes_transferred / report.total_archive_size) * 100
        if report.total_archive_size
        else 100
    )
    print(
        f"Patching [{percent:5.1f}%] : {report.entry_name} ({report.bytes_transferred}/{report.file_size} B)"
    )
    return True  # Return False to cancel cooperatively


def main() -> None:
    base_path = Path("vanilla_release.big")
    target_path = Path("modded_release.big")
    patch_disk_path = Path("delta_patch.big")

    # Provision sample baseline and updated mod archives
    base_files = {
        "data/ini/weapon.ini": b"Damage=50\nRange=200",  # Will be modified
        "data/ini/armor.ini": b"Armor=Standard",  # Unchanged
        "data/ini/deprecated.ini": b"ObsoleteFeature=1",  # Removed in target
    }

    target_files = {
        "data/ini/weapon.ini": b"Damage=120\nRange=350",  # Modified
        "data/ini/armor.ini": b"Armor=Standard",  # Unchanged (should NOT be in patch)
        "data/ini/new_ability.ini": b"Cooldown=15",  # Added
    }

    base_path.write_bytes(big.pack_to_memory(base_files))
    target_path.write_bytes(big.pack_to_memory(target_files))
    print(
        f"Generated base ({base_path.name}) and target ({target_path.name}) archives.\n"
    )

    # Generate a delta patch in memory
    print("=== Generating In-Memory Delta Patch ===")
    patch_bytes = big.create_patch_to_memory(base_path, target_path)
    print(f"Serialized patch size in memory: {len(patch_bytes)} bytes")

    # Generate a standalone delta patch directly to disk with telemetry
    print(f"\n=== Generating Disk Delta Patch ({patch_disk_path.name}) ===")
    big.create_patch(
        base_path, target_path, patch_disk_path, progress_callback=on_patch_progress
    )
    print(f"Saved delta patch to: {patch_disk_path.resolve()}")

    # Inspect the generated patch contents to verify inclusion criteria
    print("\n=== Verifying Delta Patch Archive Contents ===")
    with big.BigArchive(patch_disk_path) as patch_arc:
        entries = patch_arc.get_entries()
        print(f"Entries packed into patch ({len(entries)}):")
        for entry in entries:
            payload = patch_arc.read_entry(entry)
            print(f"  * {entry.name} ({entry.size} bytes)")
            print(f"    Payload: {payload.decode('utf-8').strip()}")

    # Clean up temporary archives
    base_path.unlink(missing_ok=True)
    target_path.unlink(missing_ok=True)
    patch_disk_path.unlink(missing_ok=True)
    print("\nCleaned up patch demo artifacts.")


if __name__ == "__main__":
    main()
