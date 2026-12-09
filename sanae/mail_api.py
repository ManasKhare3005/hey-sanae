"""/api/mail: the important-mail card (dashboard and phone), and your "important / not important".

Only what the sorter keeps is sent: sender name, subject, its one-line summary and why, the time,
and the Gmail link (opening it shows the mail in your own Gmail). Never the mail text.
"""
from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

FIELDS = ("id", "sender", "subject", "summary", "why", "date", "link", "account", "important", "by")


class MailLabel(BaseModel):
    important: bool


def register(app: FastAPI, rt):
    def sorter():
        s = getattr(rt.ctx, "mail_sorter", None)
        if s is None:
            raise HTTPException(503, "mail sorting is off (no Gmail account, or mail.sorting: false)")
        return s

    @app.get("/api/mail/important")
    def important(days: int = 1, everything: bool = False):
        days = max(1, min(days, 14))
        rows = sorter().recent(days, everything)
        return {"days": days, "mail": [{k: r.get(k) for k in FIELDS} for r in rows[:60]]}

    @app.post("/api/mail/{msgid}/label")
    def label(msgid: str, body: MailLabel):
        row = sorter().set_label(msgid, body.important)
        if row is None:
            raise HTTPException(404, "that email isn't in the sorted list any more")
        rt.bus.publish("mail", {"action": "label", "id": msgid, "important": body.important})
        return {k: row.get(k) for k in FIELDS}
