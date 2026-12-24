"""One catalogue for all errors: what went wrong, why, what to do, and whether a retry can help."""
CATALOG = {
    "auth_failure": ("Authentication failure", True, "The access token or credential was rejected or was revoked.", "Open Connections, check the credential and authorise it again. Then retry."),
    "insufficient_permissions": ("Insufficient permissions", False, "The connection has no permission for this mailbox or operation.", "Compare granted and missing permissions on the connection, grant the missing ones and retry the mailbox."),
    "api_throttling": ("API throttling", True, "The provider limited the number of requests.", "No action needed, the item is tried again later. If it repeats, lower the number of parallel mailboxes."),
    "network_failure": ("Network failure", True, "The connection to the provider broke.", "Check the internet access of the workers. The item is tried again."),
    "api_timeout": ("API timeout", True, "The provider did not answer in time.", "The item is tried again."),
    "source_unavailable": ("Source mailbox unavailable", False, "The source mailbox does not exist, has no licence or is disabled.", "Check that the user is active and has mail enabled in the source, then retry the mailbox."),
    "dest_unavailable": ("Destination mailbox unavailable", False, "The destination mailbox does not exist or has no licence.", "Create the user, assign a licence with mail, wait for the mailbox, then retry the mailbox."),
    "quota_exceeded": ("Mailbox quota exceeded", False, "The destination mailbox is full.", "Increase the quota or enable an archive in the destination, then retry the mailbox."),
    "attachment_too_large": ("Attachment too large", False, "The item is larger than the destination accepts.", "Raise the message size limit if the destination allows it, or deliver this item by hand."),
    "unsupported_message": ("Unsupported message", False, "The destination has no equivalent for this item.", "Read the description. Export this item from the source by hand if it is needed."),
    "invalid_metadata": ("Invalid metadata", False, "The destination refused a property of the item.", "Check the source item. It may be damaged."),
    "duplicate_message": ("Duplicate message", False, "The destination already holds this message.", "No action needed."),
    "calendar_conflict": ("Calendar conflict", False, "The destination calendar holds a conflicting event.", "Check the event in the destination calendar."),
    "contact_conflict": ("Contact conflict", False, "The destination holds a conflicting contact.", "Check the contact in the destination."),
    "dest_write_failure": ("Destination write failure", True, "The destination failed while it stored the item.", "The item is tried again. If it stays, look at the description."),
    "item_gone": ("Source item no longer exists", False, "The item was deleted in the source before it was copied.", "No action needed."),
    "checkpoint_expired": ("Change history expired", True, "The provider no longer keeps the changes since the last run.", "No action needed, the mailbox is listed again in full. Copied items are not copied twice."),
    "internal_error": ("Internal error", True, "The platform met an unexpected problem.", "Retry. If it stays, send the description to support."),
}


class ProviderError(Exception):
    def __init__(self, code: str, message: str, status: int = 0, retryable: bool | None = None, ambiguous=False, retry_after=0.0):
        super().__init__(message)
        self.code, self.message, self.status, self.ambiguous, self.retry_after = code, message[:1000], status, ambiguous, retry_after
        self.retryable = CATALOG[code][1] if retryable is None else retryable

    @property
    def account_level(self) -> bool:
        """The whole mailbox is affected, so trying further items makes no sense."""
        return self.code in ("auth_failure", "insufficient_permissions", "source_unavailable", "dest_unavailable", "quota_exceeded")
