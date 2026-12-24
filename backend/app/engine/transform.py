"""Folder and label rules between platforms. Works on neutral items, so each direction uses the same code."""


def place(item, dest: str, cfg: dict, folder_map: dict) -> tuple[list, str, list, list]:
    """Return (folder path, known folder, tags, notes). For Gmail tags are labels, for Microsoft 365 categories."""
    notes, tags = [], list(item.tags)
    path, known = list(item.folder), item.known
    src_labels = "system" in item.data                 # item came from Gmail
    key = "/".join(path).lower()
    if key and key in folder_map: path = [p for p in folder_map[key].split("/") if p]
    if dest == "microsoft":
        if src_labels:
            if known in ("archive", "") and tags and cfg.get("label_folders", True):
                first = tags.pop(0)                    # deepest label becomes the folder
                path, known = [p for p in folder_map.get(first.lower(), first).split("/") if p], ""
            if tags: notes.append("further labels became categories")
            tags = [t.replace(",", " ")[:255] for t in tags]
            path = [] if known else path
        return path, known, tags, notes
    if dest == "google":
        if not src_labels and tags:
            tags = [f"{cfg['category_prefix']}/{t}" if cfg.get("category_prefix") else t for t in tags]
        if not src_labels and known == "archive": path = []
        return path, known, tags, notes
    return path, known, tags, notes
