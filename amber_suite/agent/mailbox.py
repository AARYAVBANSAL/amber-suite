"""Vendor mailbox — inbox/ and outbox/ for the agent loop.

Design:
  outbox/   vendor request files; NEVER sent as real email; reviewed by a human
  inbox/    vendor replies and new documents dropped here by the user

This module is purely a file-based queue; the orchestrator reads it to discover
new information and writes outgoing requests that a human can optionally send.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class OutboxRequest:
    vendor: str
    subject: str
    body: str
    attachments: list[str] = field(default_factory=list)
    request_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"))


@dataclass
class InboxItem:
    path: Path
    vendor: str | None
    item_type: str  # "reply" | "document" | "question_answer"
    processed: bool


@dataclass
class HumanQuestion:
    question: str
    context: str = ""
    priority: str = "normal"  # "normal" | "urgent"
    question_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"))
    answer: str | None = None


class Mailbox:
    """File-based vendor communication queue.

    Parameters
    ----------
    root:
        Project root containing inbox/ and outbox/ directories.
    """

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)
        self.outbox = self.root / "outbox"
        self.inbox = self.root / "inbox"
        self._questions_file = self.inbox / "questions.json"

    def _ensure_dirs(self) -> None:
        self.outbox.mkdir(parents=True, exist_ok=True)
        self.inbox.mkdir(parents=True, exist_ok=True)

    def put_request(
        self,
        vendor: str,
        subject: str,
        body: str,
        attachments: list[str] | None = None,
    ) -> Path:
        """Write a vendor request to outbox/. Never sends email.

        Returns the path of the written file.
        """
        self._ensure_dirs()
        req = OutboxRequest(
            vendor=vendor,
            subject=subject,
            body=body,
            attachments=attachments or [],
        )
        slug = vendor.lower().replace(" ", "_")
        filename = f"{req.request_id}_{slug}.json"
        path = self.outbox / filename
        path.write_text(json.dumps(req.__dict__, indent=2))
        return path

    def list_outbox(self) -> list[OutboxRequest]:
        """Return all outgoing requests in outbox/."""
        if not self.outbox.exists():
            return []
        result = []
        for f in sorted(self.outbox.glob("*.json")):
            try:
                data = json.loads(f.read_text())
                result.append(OutboxRequest(**data))
            except Exception:  # noqa: BLE001
                pass
        return result

    def list_inbox(self) -> list[InboxItem]:
        """Return unprocessed files in inbox/ (excludes questions.json and *.processed)."""
        if not self.inbox.exists():
            return []
        result = []
        for f in sorted(self.inbox.iterdir()):
            if f.name == "questions.json" or f.suffix == ".processed":
                continue
            if not f.is_file():
                continue
            processed = (f.parent / (f.name + ".processed")).exists()
            vendor = None
            item_type = "document"
            if "_reply_" in f.name or f.name.startswith("reply_"):
                item_type = "reply"
            elif f.name.startswith("qa_"):
                item_type = "question_answer"
            result.append(InboxItem(path=f, vendor=vendor, item_type=item_type, processed=processed))
        return result

    def mark_processed(self, path: Path) -> None:
        """Mark an inbox file as processed by creating a .processed sentinel."""
        (path.parent / (path.name + ".processed")).touch()

    # ------------------------------------------------------------------
    # Human question queue
    # ------------------------------------------------------------------

    def _load_questions(self) -> list[dict]:
        if not self._questions_file.exists():
            return []
        try:
            return json.loads(self._questions_file.read_text())
        except Exception:  # noqa: BLE001
            return []

    def _save_questions(self, questions: list[dict]) -> None:
        self._ensure_dirs()
        self._questions_file.write_text(json.dumps(questions, indent=2))

    def enqueue_question(
        self,
        question: str,
        context: str = "",
        priority: str = "normal",
    ) -> HumanQuestion:
        """Add a question to the human question queue."""
        q = HumanQuestion(question=question, context=context, priority=priority)
        questions = self._load_questions()
        questions.append(q.__dict__)
        self._save_questions(questions)
        return q

    def list_questions(self, answered: bool = False) -> list[HumanQuestion]:
        """Return questions from the queue.

        Parameters
        ----------
        answered:
            If True return answered questions; if False return pending ones.
        """
        questions = self._load_questions()
        result = []
        for d in questions:
            q = HumanQuestion(**d)
            if answered == (q.answer is not None):
                result.append(q)
        return result

    def answer_question(self, question_id: str, answer: str) -> bool:
        """Record an answer to a question. Returns True if question was found."""
        questions = self._load_questions()
        for d in questions:
            if d.get("question_id") == question_id:
                d["answer"] = answer
                self._save_questions(questions)
                return True
        return False
