from pathlib import Path
import subprocess

import pytest

from .rename_proof import BRAIN, HOLDER, Difference, run


MAPPING = {"_open_turn_text": "_open_turn.text", "_open_turn_audio": "_open_turn.audio"}
OLD = """class ConversationBrain:
    def __init__(self):
        self.ready = False
        self._open_turn_text: str | None = None
        self.ready = True
        self._open_turn_audio: list[dict] = []

    def finish(self, peer):
        peer._open_turn_text = self._open_turn_text
        peer._open_turn_audio = self._open_turn_audio
"""
NEW = """from voice_runtime.open_turn import OpenTurn

class ConversationBrain:
    def __init__(self):
        self.ready = False
        self._open_turn = OpenTurn()
        self.ready = True

    def finish(self, peer):
        peer._open_turn.text = self._open_turn.text
        peer._open_turn.audio = self._open_turn.audio
"""
FIELDS = """from dataclasses import dataclass, field

@dataclass(slots=True)
class OpenTurn:
    text: str | None = None
    audio: list[dict] = field(default_factory=list)
"""


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    BRAIN.parent.mkdir()
    Path("tests").mkdir()
    BRAIN.write_text(OLD)
    subprocess.run(["git", "init", "-q"], check=True)
    subprocess.run(["git", "add", str(BRAIN)], check=True)
    subprocess.run(["git", "-c", "user.name=Proof", "-c", "user.email=proof@example.invalid",
                    "commit", "-qm", "before rename"], check=True)
    BRAIN.write_text(NEW)
    HOLDER.write_text(FIELDS)


def check(*hand):
    run("HEAD", MAPPING, [BRAIN.parent, Path("tests")], hand)


def test_accepts_constructor_defaults_and_reads_and_writes(repo, capsys):
    check()
    assert "voice_runtime/brain.py: 4 renamed places, 2 initial values" in capsys.readouterr().out


@pytest.mark.parametrize(("original", "replacement"), [
    ("peer._open_turn.text", "peer._open_turn_text"),
    ("= self._open_turn.text", "= peer._open_turn.text"),
    ("        peer._open_turn.text = self._open_turn.text\n        peer._open_turn.audio = self._open_turn.audio",
     "        peer._open_turn.audio = self._open_turn.audio\n        peer._open_turn.text = self._open_turn.text"),
    ("        self._open_turn = OpenTurn()\n        self.ready = True",
     "        self.ready = True\n        self._open_turn = OpenTurn()"),
], ids=["omitted", "changed-expression", "changed-order", "relocated-holder"])
def test_rejects_nonmechanical_code(repo, original, replacement):
    BRAIN.write_text(NEW.replace(original, replacement))
    with pytest.raises(Difference, match=r"(?s)syntax tree differs.*old voice_runtime/brain.py:.*new voice_runtime/brain.py:"):
        check()


@pytest.mark.parametrize("source", ['name = "_open_turn_text"', "marker(_open_turn_audio=[])"],
                         ids=["string", "keyword"])
def test_checks_new_and_hand_edited_files_for_old_names(repo, source):
    path = Path("tests/standin.py")
    path.write_text(source)
    with pytest.raises(Difference, match="old name remains"):
        check(path)


def test_rejects_a_different_initial_value(repo):
    HOLDER.write_text(FIELDS.replace("= None", '= ""'))
    with pytest.raises(Difference, match="default differs for text"):
        check()


def test_rejects_hand_edited_runtime(repo):
    with pytest.raises(Difference, match="hand-edited path must be under tests/"):
        check(BRAIN)
