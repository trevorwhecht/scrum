"""The committed source of the iPhone `Claude Voice Note` shortcut."""
import plistlib
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / "docs" / "shortcuts" / "claude-voice-note.xml"
PREFIX = "is.workflow.actions."


def actions():
    """(short identifier, parameters) for each action, comments left out."""
    with SOURCE.open("rb") as f:
        found = plistlib.load(f)["WFWorkflowActions"]
    return [(a["WFWorkflowActionIdentifier"].removeprefix(PREFIX), a["WFWorkflowActionParameters"])
            for a in found if a["WFWorkflowActionIdentifier"] != PREFIX + "comment"]


class VoiceNoteShortcutTest(unittest.TestCase):
    def test_dictates_first_and_uses_only_built_in_actions(self):
        self.assertEqual([name for name, _ in actions()],
                         ["dictatetext", "conditional", "setclipboard", "url", "openurl", "conditional"])

    def test_nothing_is_copied_or_opened_without_dictated_words(self):
        steps = actions()
        dictated = steps[0][1]["UUID"]
        start, end = steps[1][1], steps[-1][1]
        self.assertEqual((start["WFControlFlowMode"], start["WFCondition"]), (0, 100))  # has any value
        self.assertEqual(start["WFInput"]["Variable"]["Value"]["OutputUUID"], dictated)
        self.assertEqual((end["WFControlFlowMode"], end["GroupingIdentifier"]),
                         (2, start["GroupingIdentifier"]))
        self.assertEqual(steps[2][1]["WFInput"]["Value"]["OutputUUID"], dictated)

    def test_opens_a_new_chat_link_that_carries_no_text(self):
        steps = actions()
        self.assertEqual(steps[3][1]["WFURLActionURL"], "https://claude.ai/new")
        self.assertEqual(steps[4][1]["WFInput"]["Value"]["OutputUUID"], steps[3][1]["UUID"])


if __name__ == "__main__":
    unittest.main()
