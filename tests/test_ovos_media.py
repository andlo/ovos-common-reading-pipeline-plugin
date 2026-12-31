"""Setting "player": "ovos-media" (OpenVoiceOS/ovos-media#240): the story is
handed to the media player as a playlist of sentences with tts// uris, and
this plugin's own "pause" and "continue" are passed on to the player."""
import sys

import ovos_ocp_tts_plugin as tts
import pytest
from ovos_bus_client.message import Message

from conftest import module
from test_dispatch import PROVIDER, SENTENCES, Recorder, _dispatch, _start


@pytest.fixture
def media(tmp_path, monkeypatch):
    plugin, bus = _start(tmp_path, monkeypatch)
    plugin.settings["player"] = "ovos-media"
    monkeypatch.setattr(module, "OCP_STARTING", 0)  # nothing comes in the wrong order here
    yield plugin, bus
    plugin.stop()


def _read(plugin, bus, session_id="default", lang="en-US"):
    _dispatch(plugin, bus, session_id, "read_content", {"title": "rapunzel"}, lang=lang)
    reading = plugin._readings.get(session_id)
    if reading is not None and reading.thread is not None:
        reading.thread.join(30)


def test_the_story_goes_to_the_player_as_sentences(media):
    plugin, bus = media
    seen = Recorder(bus, module.OCP_PLAY, "speak")
    _read(plugin, bus, lang="da-DK")

    [(_, play)] = seen.of(module.OCP_PLAY)
    playlist = play.data["playlist"]
    assert [tts.parse_tts_uri(e["uri"]) for e in playlist] == [("da-DK", s) for s in SENTENCES]
    assert play.data["media"] == playlist[0]
    assert {e["title"] for e in playlist} == {"Rapunzel"}
    assert {e["artist"] for e in playlist} == {"Andrew Lang"}
    # nothing of the story is spoken by the plugin itself
    assert not [m for _, m in seen.of("speak") if m.data["utterance"] in SENTENCES]
    # to the session that asked, the way every reply of the turn goes
    assert play.context["session"]["session_id"] == "default"


def test_the_player_has_it_so_the_plugin_is_not_reading(media):
    plugin, bus = media
    _read(plugin, bus)
    assert not plugin._is_reading("default")
    assert plugin._reads_through_media("default")
    assert plugin._last_content("default")["content_id"] == "rapunzel"


def test_a_bookmark_starts_the_player_where_it_stopped(media):
    plugin, bus = media
    seen = Recorder(bus, module.OCP_PLAY)
    reading = plugin._begin_reading(None, {"skill_id": PROVIDER, "content_id": "rapunzel",
                                           "title": "Rapunzel"}, "en-US")
    plugin._read_sentences(None, reading, 7)
    [(_, play)] = seen.of(module.OCP_PLAY)
    assert tts.parse_tts_uri(play.data["media"]["uri"])[1] == SENTENCES[7]
    assert len(play.data["playlist"]) == len(SENTENCES)


def test_the_player_shows_the_book_its_author_and_cover(media):
    plugin, bus = media
    seen = Recorder(bus, module.OCP_PLAY)
    cover = "https://books.example.com/covers/ivanov.jpg"
    reading = plugin._begin_reading(None, {"skill_id": PROVIDER, "content_id": "rapunzel", "title": "Ivanov",
                                           "author": "Anton Chekhov", "image": cover}, "en-US")
    plugin._read_sentences(None, reading, 0)
    [(_, play)] = seen.of(module.OCP_PLAY)
    for entry in play.data["playlist"]:
        assert (entry["title"], entry["artist"], entry["image"]) == ("Ivanov", "Anton Chekhov", cover)


class FakePlayer:
    """ovos-media as far as the plugin sees it: it answers "status", reports
    its status when it moves to another track, stops or has played its
    queue to the end."""

    def __init__(self, bus):
        self.bus = bus
        self.state = 1  # PLAYING
        self.position = 0
        self.size = 0
        self.title = ""
        bus.on(module.OCP_PLAY, self.on_play)
        bus.on(module.OCP_PAUSE, lambda m: setattr(self, "state", 2))
        bus.on(module.OCP_RESUME, lambda m: setattr(self, "state", 1))
        bus.on(module.OCP_STOP, lambda m: self.stop())
        bus.on(module.OCP_NEXT, lambda m: self.next())
        bus.on(module.OCP_STATUS, lambda m: bus.emit(m.response(self.status())))

    def on_play(self, message):
        playlist = message.data["playlist"]
        self.size, self.title = len(playlist), message.data["media"]["title"]
        self.state = 1
        self.go_to(playlist.index(message.data["media"]))

    def status(self):
        return {"player_state": self.state, "playlist_position": self.position,
                "playlist_size": self.size, "title": self.title}

    def go_to(self, position):
        """What ovos-media's set_now_playing() reports."""
        self.position = position
        self.bus.emit(Message(module.OCP_STATUS_RESPONSE, self.status()))

    def stop(self):
        """Its stop: the state is reported, then the queue is cleared."""
        self.state = 0
        self.bus.emit(Message(module.OCP_STATUS_RESPONSE, self.status()))
        self.size, self.title, self.position = 0, "", 0

    def play_song(self, state=1):
        """Something else than the story."""
        self.size, self.title, self.state = 3, "Some Song", state
        self.go_to(1)

    def next(self):
        if self.position < self.size - 1:
            return self.go_to(self.position + 1)
        self.state = 0  # past the end: now-playing is not emptied
        self.bus.emit(Message(module.OCP_STATUS_RESPONSE, self.status()))

    def finish(self):
        self.go_to(self.size - 1)
        # the end of the track empties now-playing before the stop is reported
        self.title, self.state = "", 0
        self.bus.emit(Message(module.OCP_STATUS_RESPONSE, self.status()))


@pytest.fixture
def player(media):
    plugin, bus = media
    return plugin, bus, FakePlayer(bus)


def test_pause_and_continue_are_the_players(player):
    plugin, bus, _ = player
    seen = Recorder(bus, module.OCP_PAUSE, module.OCP_RESUME, module.OCP_PLAY)
    _read(plugin, bus)

    _dispatch(plugin, bus, "default", "pause")
    _dispatch(plugin, bus, "default", "continue")
    assert len(seen.of(module.OCP_PAUSE)) == 1
    assert len(seen.of(module.OCP_RESUME)) == 1
    assert len(seen.of(module.OCP_PLAY)) == 1  # continue resumes, it does not start over
    assert not plugin._is_reading("default")


def test_the_bookmark_follows_the_player(player):
    plugin, bus, fake = player
    _read(plugin, bus)
    fake.go_to(5)
    key = plugin._progress_key(plugin._last_content("default"))
    assert plugin.settings["sessions"]["default"]["progress"][key] == 5


def test_another_playlist_does_not_move_the_bookmark(player):
    plugin, bus, fake = player
    _read(plugin, bus)
    fake.go_to(4)
    bus.emit(Message(module.OCP_STATUS_RESPONSE, {"playlist_position": 1, "playlist_size": 3,
                                                  "title": "Some Song", "player_state": 1}))
    key = plugin._progress_key(plugin._last_content("default"))
    assert plugin.settings["sessions"]["default"]["progress"][key] == 4


def test_continue_after_a_stop_starts_again_at_the_bookmark(player):
    plugin, bus, fake = player
    seen = Recorder(bus, module.OCP_PLAY, module.OCP_RESUME)
    _read(plugin, bus)
    fake.go_to(6)
    fake.stop()  # "stop": the player has let go of the story

    _dispatch(plugin, bus, "default", "continue")
    reading = plugin._readings.get("default")
    if reading is not None and reading.thread is not None:
        reading.thread.join(30)
    plays = seen.of(module.OCP_PLAY)
    assert len(plays) == 2 and not seen.of(module.OCP_RESUME)
    assert tts.parse_tts_uri(plays[1][1].data["media"]["uri"])[1] == SENTENCES[6]


def test_read_to_the_end_it_closes_with_the_source(player):
    plugin, bus, fake = player
    said = Recorder(bus, "speak")
    _read(plugin, bus)
    fake.finish()

    closing = [m for _, m in said.of("speak")
               if (m.data.get("meta") or {}).get("dialog") == "finished_reading"]
    assert len(closing) == 1
    assert closing[0].context["session"]["session_id"] == "default"
    assert not plugin._reads_through_media("default")
    assert plugin._last_content("default") is None  # nothing left to continue


def _closings(said):
    return [m for _, m in said.of("speak") if (m.data.get("meta") or {}).get("dialog") == "finished_reading"]


def test_the_player_is_asked_to_leave_the_ending_to_us(media):
    plugin, bus = media
    seen = Recorder(bus, module.OCP_PLAY)
    _read(plugin, bus)
    assert seen.of(module.OCP_PLAY)[0][1].data["announce_end"] is False


def test_a_stop_on_the_last_sentence_is_not_the_end(player):
    """Stopped there, the last sentence is still to be heard."""
    plugin, bus, fake = player
    said = Recorder(bus, "speak")
    _read(plugin, bus)
    fake.go_to(fake.size - 1)
    last = fake.position
    fake.stop()  # the player's own stop button
    assert not _closings(said)
    key = plugin._progress_key(plugin._last_content("default"))
    assert plugin.settings["sessions"]["default"]["progress"][key] == last


def test_a_player_that_stops_in_the_middle_is_not_the_end(player):
    plugin, bus, fake = player
    said = Recorder(bus, "speak")
    _read(plugin, bus)
    fake.go_to(3)
    fake.title, fake.state = "", 0
    bus.emit(Message(module.OCP_STATUS_RESPONSE, fake.status()))
    assert not _closings(said)
    assert plugin._last_content("default")


def test_next_on_the_last_sentence_ends_the_story(player):
    plugin, bus, fake = player
    said = Recorder(bus, "speak", module.OCP_STOP)
    _read(plugin, bus)
    fake.go_to(fake.size - 2)
    bus.emit(Message(module.OCP_NEXT))
    assert not _closings(said)
    assert not said.of(module.OCP_STOP)
    bus.emit(Message(module.OCP_NEXT))
    assert len(_closings(said)) == 1
    assert len(said.of(module.OCP_STOP)) == 1  # the last sentence is not read under the closing line
    assert plugin._last_content("default") is None


@pytest.mark.parametrize("lang, utterance", [("en-us", "pause the story"), ("da-dk", "pause historien")])
def test_pause_is_ours_to_match_while_the_player_reads(media, lang, utterance):
    """Nobody "plays" a fairy tale: the reading words stay this plugin's,
    also while the player has the story."""
    from conftest import session_message
    plugin, bus = media
    asking = session_message("default", "recognizer_loop:utterance", lang=lang)
    assert plugin.match_high([utterance], lang, asking) is None  # nothing read yet
    _read(plugin, bus)
    match = plugin.match_high([utterance], lang, asking)
    assert match is not None and match.match_type.endswith(":pause")


def test_without_the_extractor_it_is_read_the_usual_way(media, monkeypatch):
    plugin, bus = media
    monkeypatch.setitem(sys.modules, "ovos_ocp_tts_plugin", None)  # import fails
    seen = Recorder(bus, module.OCP_PLAY, "speak")
    _read(plugin, bus)
    assert not seen.of(module.OCP_PLAY)
    assert [m.data["utterance"] for _, m in seen.of("speak")
            if m.data["utterance"] in SENTENCES] == SENTENCES
    assert not plugin._reads_through_media("default")


def test_speak_stays_the_default(tmp_path, monkeypatch):
    plugin, bus = _start(tmp_path, monkeypatch)
    try:
        seen = Recorder(bus, module.OCP_PLAY)
        _read(plugin, bus)
        assert not seen.of(module.OCP_PLAY)
    finally:
        plugin.stop()


def test_every_sentence_has_a_uri_of_its_own(media, monkeypatch):
    """The player finds its place by uri: a repeated sentence must not send
    the bookmark back to the first one."""
    plugin, bus = media
    text = ["Knock knock. Who is there? The wolf. Who is there? The end. Knock knock."]
    monkeypatch.setattr(plugin, "_fetch_content", lambda *a, **kw: text)
    seen = Recorder(bus, module.OCP_PLAY)
    reading = plugin._begin_reading(None, {"skill_id": PROVIDER, "content_id": "wolf", "title": "Wolf"}, "en-US")
    entry = plugin._session_entry("default", create=True)
    entry["progress_splitter"][plugin._progress_key(reading.candidate)] = module.SPLITTER_VERSION
    plugin._read_sentences(None, reading, 3)
    [(_, play)] = seen.of(module.OCP_PLAY)
    uris = [e["uri"] for e in play.data["playlist"]]
    assert len(uris) == 6 and len(set(uris)) == 6
    assert uris.index(play.data["media"]["uri"]) == 3


def test_continue_does_not_resume_a_paused_song(player):
    plugin, bus, fake = player
    seen = Recorder(bus, module.OCP_PLAY, module.OCP_RESUME)
    _read(plugin, bus)
    fake.go_to(4)
    fake.stop()
    fake.play_song(state=2)

    _dispatch(plugin, bus, "default", "continue")
    reading = plugin._readings.get("default")
    if reading is not None and reading.thread is not None:
        reading.thread.join(30)
    assert not seen.of(module.OCP_RESUME)
    assert tts.parse_tts_uri(seen.of(module.OCP_PLAY)[-1][1].data["media"]["uri"])[1] == SENTENCES[4]


def test_a_paused_song_with_the_story_still_remembered_is_not_the_story(player):
    """Asked directly, before any status has told us about the song."""
    plugin, bus, fake = player
    _read(plugin, bus)
    fake.size, fake.title, fake.state = 3, "Some Song", 2
    assert not plugin._media_is_paused()


@pytest.mark.parametrize("let_go", ["stop", "play_song"])
def test_pause_is_not_ours_when_the_player_has_let_go(player, let_go):
    from conftest import session_message
    plugin, bus, fake = player
    asking = session_message("default", "recognizer_loop:utterance", lang="en-us")
    _read(plugin, bus)
    assert plugin.match_high(["pause"], "en-us", asking) is not None
    getattr(fake, let_go)()
    assert plugin.match_high(["pause"], "en-us", asking) is None
    assert plugin.match_high(["hold on"], "en-us", asking) is None


def test_what_the_player_had_before_does_not_take_the_story_away(media):
    """The player reports the song it stops before it starts on the story."""
    plugin, bus = media
    _read(plugin, bus)
    bus.emit(Message(module.OCP_STATUS_RESPONSE, {"playlist_position": 1, "playlist_size": 3,
                                                  "title": "Some Song", "player_state": 0}))
    assert plugin._reads_through_media("default")


def test_a_satellites_story_is_read_the_usual_way(media):
    """ovos-media drops what another session than the device's own asks for."""
    plugin, bus = media
    seen = Recorder(bus, module.OCP_PLAY, "speak")
    _read(plugin, bus, session_id="satellite")
    assert not seen.of(module.OCP_PLAY)
    assert [m.data["utterance"] for _, m in seen.of("speak")
            if m.data["utterance"] in SENTENCES] == SENTENCES


def test_a_player_that_takes_every_session_gets_the_satellites_story(media, monkeypatch):
    plugin, bus = media
    monkeypatch.setattr(module, "Configuration", lambda: {"media": {"validate_source": False}})
    seen = Recorder(bus, module.OCP_PLAY)
    _read(plugin, bus, session_id="satellite")
    assert len(seen.of(module.OCP_PLAY)) == 1


DEACTIVATE = "intent.service.skills.deactivate"


def _stop(plugin):
    """"Stop", sent to this plugin as the skill that was active last."""
    from conftest import session_message
    message = session_message("default", f"{plugin.skill_id}.stop", lang="en-us")
    can_stop = plugin.can_stop(message)
    plugin._handle_session_stop(message)
    return can_stop


@pytest.mark.parametrize("paused", [False, True])
def test_stop_stops_the_player_the_first_time(player, paused):
    plugin, bus, fake = player
    seen = Recorder(bus, module.OCP_STOP, "speak", DEACTIVATE)
    _read(plugin, bus)
    fake.go_to(5)
    if paused:
        _dispatch(plugin, bus, "default", "pause")
    assert _stop(plugin)
    [(_, stop)] = seen.of(module.OCP_STOP)
    assert stop.context["session"]["session_id"] == "default"
    assert fake.state == 0 and seen.of(DEACTIVATE)
    assert [m for _, m in seen.of("speak") if (m.data.get("meta") or {}).get("dialog") == "stop_reading"]
    assert not plugin._reads_through_media("default")
    key = plugin._progress_key(plugin._last_content("default"))
    assert plugin.settings["sessions"]["default"]["progress"][key] == 5  # "continue" knows where


@pytest.mark.parametrize("over", ["finish", "play_song"])
def test_stop_is_not_ours_when_the_story_is_over(player, over):
    plugin, bus, fake = player
    seen = Recorder(bus, module.OCP_STOP, DEACTIVATE)
    _read(plugin, bus)
    seen_before = len(seen.of(DEACTIVATE))
    getattr(fake, over)()
    assert len(seen.of(DEACTIVATE)) == seen_before + 1
    assert not _stop(plugin)
    assert not seen.of(module.OCP_STOP)


def test_stopped_and_playing_heard_the_other_way_round(player, monkeypatch):
    """The bus runs handlers side by side: the "stopped" from before the
    first sentence can be heard after its "playing"."""
    monkeypatch.setattr(module, "OCP_STARTING", 60)
    plugin, bus, fake = player
    said = Recorder(bus, "speak")
    _read(plugin, bus)
    bus.emit(Message(module.OCP_STATUS_RESPONSE, dict(fake.status(), player_state=0)))
    assert plugin._reads_through_media("default")
    fake.finish()
    assert len(_closings(said)) == 1


def test_the_player_saves_the_place_with_the_bookmark(player):
    """The sentence the player is at is kept with its number (#61)."""
    plugin, bus, fake = player
    _read(plugin, bus)
    fake.go_to(5)
    key = plugin._progress_key(plugin._last_content("default"))
    assert plugin.settings["sessions"]["default"]["progress_place"][key] == SENTENCES[4:7]
