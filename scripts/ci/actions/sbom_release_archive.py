#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Validate the original Actions ZIP before extraction can hide duplicate names."""

import shutil
import stat
import zipfile
from pathlib import Path

from sbom_release_inputs import CheckError, fail, report_duplicates, shown


def unpack(root: Path, *, names: list[str], destination: Path) -> Path:
    """Copy only flat regular files from the single raw download to a private dir."""
    downloads = list(root.iterdir())
    if len(downloads) != 1 or not stat.S_ISREG(downloads[0].lstat().st_mode):
        fail("expected one regular SBOM artifact archive")
        raise CheckError
    try:
        with zipfile.ZipFile(downloads[0]) as archive:
            members = archive.infolist()
            if report_duplicates([m.orig_filename for m in members], label="the ZIP"):
                raise CheckError
            for member in members:
                # orig_filename retains embedded NULs and unnormalised separators.
                mode = member.external_attr >> 16
                if (
                    member.orig_filename not in names
                    or member.orig_filename != member.filename
                    or stat.S_IFMT(mode) not in (0, stat.S_IFREG)
                    or member.external_attr & 0x10
                ):
                    fail(f"unexpected SBOM ZIP entry '{shown(member.orig_filename)}'")
                    raise CheckError
            destination.mkdir(mode=0o700)
            for member in members:
                target = destination / member.filename
                with archive.open(member) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile):
        fail("cannot read SBOM artifact archive")
        raise CheckError from None
    return destination
