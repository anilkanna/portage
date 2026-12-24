"""Common internal interface. Adapters translate between a provider and the neutral items below."""
from dataclasses import dataclass, field

MAIL, CAL, CON = "mail", "calendar", "contacts"
# Neutral names for special mail folders
KNOWN = ("inbox", "sent", "drafts", "archive", "trash", "junk")


@dataclass
class Container:
    id: str
    path: list            # ["Projects", "2024"]
    known: str = ""       # one of KNOWN, or "primary" for the main calendar
    count: int | None = None
    details: dict = field(default_factory=dict)


@dataclass
class Ref:
    id: str
    container: str = ""
    size: int = 0
    change_key: str = ""
    deleted: bool = False
    meta: dict = field(default_factory=dict)     # technical flags only, never content


@dataclass
class Page:
    refs: list
    cursor: dict          # state to continue from; persisted after every page
    done: bool


@dataclass
class Item:
    """kind: mail (raw RFC 5322 bytes), event or contact (neutral dict), native (provider to same provider transfer format)"""
    kind: str
    raw: bytes = b""
    data: dict = field(default_factory=dict)
    native: str = ""
    folder: list = field(default_factory=list)       # path for the destination
    known: str = ""
    tags: list = field(default_factory=list)         # further labels or categories, as paths joined with "/"
    read: bool = True
    flagged: bool = False
    importance: str = "normal"
    draft: bool = False
    received: float = 0.0                            # epoch seconds
    size: int = 0
    message_id: str = ""
    notes: list = field(default_factory=list)


@dataclass
class Created:
    id: str
    notes: list = field(default_factory=list)


class Provider:
    platform = ""
    workloads: tuple = ()
    can_write = False

    def __init__(self, conn_id: str, creds: dict, details: dict):
        self.conn_id, self.creds, self.details = conn_id, creds, details

    def connect(self): ...
    def validate_connection(self) -> dict: raise NotImplementedError
    def discover_users(self) -> list[dict]: raise NotImplementedError
    def discover_mailboxes(self, email: str, deep=False) -> dict: raise NotImplementedError
    def containers(self, email, workload) -> list[Container]: raise NotImplementedError
    def ensure_container(self, email, workload, path, known="", details=None) -> str: raise NotImplementedError
    def discover_items(self, email, workload, cursor: dict, filters) -> Page: raise NotImplementedError
    def read_item(self, email, workload, ref: Ref, target: str) -> Item: raise NotImplementedError
    def create_destination_item(self, email, workload, item: Item, container_id: str, tag_ids: list, stamp: str) -> Created: raise NotImplementedError
    def find_existing(self, email, workload, item: Item, stamp: str) -> list[str]: raise NotImplementedError      # every copy that could be this item
    def update_destination_item(self, email, workload, dest_id, item: Item, container_id: str, tag_ids: list, stamp: str) -> Created: raise NotImplementedError
    def list_changes(self, email, workload, cursor: dict) -> Page: raise NotImplementedError
    def create_checkpoint(self, email, workload) -> dict: return {}
    def validate_item(self, email, workload, dest_id) -> dict | None: raise NotImplementedError
    def disconnect(self): ...
