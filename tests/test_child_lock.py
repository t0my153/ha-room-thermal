"""Offline tests for child-lock discovery helpers. Run: python3 tests/test_child_lock.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "custom_components", "room_thermal"))
from child_lock import _as_entity_list, _is_child_lock  # noqa: E402


class _Entry:
    def __init__(self, entity_id="", unique_id="", original_name=None, name=None):
        self.entity_id = entity_id
        self.unique_id = unique_id
        self.original_name = original_name
        self.name = name


def test_is_child_lock_matches_variants():
    assert _is_child_lock(_Entry(entity_id="switch.heizkorper_bad_child_lock"))
    assert _is_child_lock(_Entry(original_name="Child lock"))
    assert _is_child_lock(_Entry(name="Kindersicherung"))
    assert not _is_child_lock(_Entry(entity_id="switch.heizkorper_bad", original_name="Heizung"))
    assert not _is_child_lock(_Entry())


def test_as_entity_list():
    assert _as_entity_list(None) == []
    assert _as_entity_list("") == []
    assert _as_entity_list("climate.a") == ["climate.a"]
    assert _as_entity_list(["climate.a", None, "", "climate.b"]) == ["climate.a", "climate.b"]


if __name__ == "__main__":
    test_is_child_lock_matches_variants()
    test_as_entity_list()
    print("child_lock tests ok")
