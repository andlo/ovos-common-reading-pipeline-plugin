"""Something a skill reads itself ("own" in its vocabulary) is left to that skill's own intents, also when a provider's
name is part of it: the magazine "Emkay Out Loud", and a provider called "Emkay"."""
import pytest
from ovos_bus_client.message import Message

from conftest import announce_typical_providers, session_message


@pytest.fixture
def told(plugin):
    announce_typical_providers(plugin)
    for data in ({"skill_id": "about", "lang": "en-us", "content_types": {"announcement": ["announcement"]}, "collections": ["emkay"]},
                 {"skill_id": "magazine", "lang": "en-US", "own": ["Emkay Out Loud", "the emkay magazine"]}):
        plugin._handle_vocabulary(Message("ovos.common_reading.vocabulary", data))
    return plugin


def match(plugin, sentence):
    return plugin.match([sentence], "en-us", session_message(lang="en-us"))


@pytest.mark.parametrize("sentence", ["read Emkay Out Loud", "read me the Emkay magazine", "read issue 1 of emkay out loud"])
def test_left_to_the_skill(told, sentence):
    assert match(told, sentence) is None


def test_the_rest_is_as_before(told):
    assert match(told, "read the announcement from emkay") is not None
    told._handle_vocabulary(Message("ovos.common_reading.vocabulary", {"skill_id": "magazine", "remove": True}))
    assert match(told, "read emkay out loud") is not None
