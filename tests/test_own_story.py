"""\"Tell me your story\" asks the device about itself: match() leaves it to the
skill that tells it, and still claims a story that has a subject."""
import pytest

from conftest import announce_typical_providers, session_message

OWN = [("en-us", "tell me your story"), ("da-dk", "fortæl mig din historie"), ("da-dk", "fortæl din historie"),
       ("de-de", "erzähl mir deine geschichte"), ("es-es", "cuéntame tu historia"), ("fr-fr", "raconte-moi ton histoire"),
       ("it-it", "raccontami la tua storia"), ("nl-nl", "vertel me je verhaal"), ("pt-pt", "conta-me a tua história")]
STORIES = [("en-us", "tell me a story"), ("da-dk", "fortæl mig en historie"), ("nl-nl", "vertel me een verhaal")]


@pytest.fixture(scope="module")
def trained():
    return {}  # locale folder -> container, trained once for the whole module


@pytest.fixture
def plugin(plugin, trained):
    plugin._intent_containers = trained
    announce_typical_providers(plugin)
    return plugin


@pytest.mark.parametrize("lang,utterance", OWN)
def test_the_devices_own_story_is_left_to_the_skill_that_tells_it(plugin, lang, utterance):
    assert plugin.match([utterance], lang, session_message(lang=lang)) is None


@pytest.mark.parametrize("lang,utterance", STORIES)
def test_a_story_is_still_claimed(plugin, lang, utterance):
    assert plugin.match([utterance], lang, session_message(lang=lang)) is not None


def test_only_at_the_end(plugin):
    assert plugin._asks_for_own_story("Tell me your story, please?", "en-us") is False
    assert plugin._asks_for_own_story("tell me your story?", "en-us") is True
    assert plugin._asks_for_own_story("read me your story about the fox", "en-us") is False
