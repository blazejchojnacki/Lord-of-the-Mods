# Lord-of-the-Mods
# Security Policy

## Supported Versions

| Version | Supported          |
| ------- | ------------------ |
| 0.12.x  | :white_check_mark: |

## Reporting a Vulnerability

Lord of the Mods processes untrusted binary `.big` archives, `.map` world data containers (with `EAR\0` RefPack streams capped at 128 MiB compressed, 256 MiB uncompressed, 64× amplification ratio with a 16 MiB floor, 65,536 TOC entries, 24-bit TOC IDs, and nesting depth 32), `.ini`/`.inc`/`.lua`/`.str` configuration and script files, and `lotm.modstack` transactional deployment stores and Template-1 manifests. If you discover a security vulnerability (such as a path traversal, NTFS Alternate Data Stream or reparse-point/junction bypass, store-boundary or lockfile evasion, `#include` virtual chroot evasion, integer or 32-bit SAGE buffer overflow, or memory/stack exhaustion exploit):

1. **Do not open a public GitHub issue.**
2. Send a vulnerability report directly to [blazej.chojnacki@outlook.com](mailto:blazej.chojnacki@outlook.com).
3. Include a minimal reproduction case (e.g., a sample malformed `.big` or `.ini` file) and details of the expected vs. observed behavior.

Security reports will be acknowledged within 48 hours, and a patch will be released before public disclosure.
