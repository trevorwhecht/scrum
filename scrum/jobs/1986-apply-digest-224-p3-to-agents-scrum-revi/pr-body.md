Apply digest 224 p3 to agents/scrum-review-ux.md

- Replaced the one occurrence of the old text in `agents/scrum-review-ux.md` with the digest's new text, byte for byte. The new text adds the offline fallback (symlink WORKTREE's `node_modules` and run `next dev --webpack`) and shortens the additive clause and the isolation rule. The file got shorter: 22374 → 22314 characters.
- `tests/test_contracts.py`: updated the `test_review_ui_ux_read_shared_render_base` pin for review-ux ("instead of a BASE worktree") and added an assert for the offline clause.

Fast lane: check gate + code review. Spec and review: scrum/jobs/1986-apply-digest-224-p3-to-agents-scrum-revi/
