"""Flat-folder staging. The preview never changes a profile."""
from pathlib import Path
from .builder_profile import (BuilderError, add_document, digest, file_bytes, checked_root, packed)


def stage_folder(profile, folder: Path, confirmation: str | None):
    location=checked_root(folder.absolute())
    if location.is_relative_to(profile.root) or profile.root.is_relative_to(location):
        raise BuilderError("Choose a separate incoming folder outside your profile.")
    with profile.state() as state:
        profile_id=state["profile_id"]
    batch=[]
    for f in sorted(location.iterdir(),key=lambda p:(p.name.casefold(),p.name)):
        row={"filename":f.name}
        if f.is_symlink() or f.is_junction() or not f.is_file() or f.name.startswith("."):
            row["state"]="skipped"
        elif f.suffix.casefold() not in {".pdf",".png",".jpg",".jpeg",".txt"}:
            row["state"]="unsupported"
        else:
            try:
                row.update(sha256=digest(file_bytes(f)),state="candidate")
            except (BuilderError,OSError):
                row["state"]="unavailable"
        batch.append(row)
    signature=digest(packed([profile_id,batch]))
    if confirmation is None:
        return dict(preview=signature,files=batch,next="Check all names and the destination. Repeat with --confirm and the exact preview digest.")
    if confirmation!=signature:
        raise BuilderError("Source listing, content or profile differs. Inspect a new preview.")
    for row in batch:
        if row["state"]!="candidate":
            continue
        name=row["filename"]
        data=file_bytes(location/name)
        if digest(data)!=row["sha256"]:
            raise BuilderError("Input changed. Already staged documents are safe. Repeat the preview.")
        with profile.state(write=True) as state:
            if state["profile_id"]!=profile_id:
                raise BuilderError("Profile binding changed.")
            doc,duplicate=add_document(profile,state,name,data)
            row.update(state="exact_copy" if duplicate else doc["preview_state"],pages=len(doc["pages"]))
    return dict(files=batch,next="Inspect the board and each original. No identity or field was approved.")
