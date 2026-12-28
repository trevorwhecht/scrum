Backlog: add
Item: message_helper revise takes a draft id and a body (--body "<words>"): it stores those exact words with no model call under a new id (16 hex, mode 0600, revises = old id, no facts, sent None), and retires the old draft with retired = new id under the same file lock as the facts revise; it sends nothing. It refuses blank words and a sent, retired or unreadable draft. Needed by trevskills-scrum board.py edit_draft (from 3436-worked-around-in-job-3251-edit-draft-in)
Project: messageManager
