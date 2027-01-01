"""The dashboard's Chat tab: a typed line is passed on to her, and the page is given the conversation.

The user, 31 December, 19:57: a chat on the dashboard "that behaves just like speaking to the device"; 19:59:
"if typed, reponse should be text only in the dashboard. puck only reponsds when spoken to". The server's part
(Aura connectivity's, aura/device/upload.py, Chat): POST /chat passes a typed line on as "chat.typed", and
GET /chat?after=AT gives the turns, spoken and typed, as the bus says them. The answering is the
conversation's (Aura Latency/quality's), and stood in for here by what it says on the bus. These run the
real server over HTTPS, as tests/aura/test_upload_page.py does and with its fixtures.
"""

import json
import time

import pytest

from test_upload_page import certificate, data, documents, request, server, upload  # noqa: F401


@pytest.fixture
def chat(server):
    from core.bus import bus
    typed = []
    bus.clear()
    bus.on("chat.typed", lambda **said: typed.append(said))
    server.chat.listen()
    yield type("Heard", (), {"bus": bus, "typed": typed, "server": server})()
    server.chat.close()
    bus.clear()


def send(server, text, **more):
    status, _headers, body = request(server, "POST", "/chat", body=json.dumps({"text": text}), **more)
    return status, json.loads(body)


def since(server, at=0):
    status, headers, body = request(server, "GET", f"/chat?after={at}")
    assert status == 200, body
    assert headers.get("Cache-Control") == "no-store"
    return json.loads(body)


def test_a_typed_line_is_passed_on_and_its_answer_is_given_sentence_by_sentence(chat, capfd):
    status, answer = send(chat.server, "  When does the lease end?  ")
    assert status == 200 and answer["n"] == 1
    assert chat.typed == [{"id": 1, "text": "When does the lease end?"}]
    first = since(chat.server)
    assert first["turns"] == [{"n": 1, "by": "typed", "asked": "When does the lease end?", "answer": [],
                               "done": False, "refused": ""}]
    chat.bus.emit("llm.started", text="When does the lease end?", typed=1)
    chat.bus.emit("llm.sentence", text="It ends on 31 August 2027.")
    after_one = since(chat.server, first["at"])
    assert after_one["turns"][0]["answer"] == ["It ends on 31 August 2027."] and not after_one["turns"][0]["done"]
    chat.bus.emit("llm.sentence", text="Notice is three months.")
    chat.bus.emit("llm.finished")
    done = since(chat.server, after_one["at"])
    assert done["turns"] == [{"n": 1, "by": "typed", "asked": "When does the lease end?",
                              "answer": ["It ends on 31 August 2027.", "Notice is three months."],
                              "done": True, "refused": ""}]
    assert since(chat.server, done["at"]) == {"turns": [], "at": done["at"]}, "nothing new: nothing given"
    log = capfd.readouterr().out
    assert "[upload] A line typed on the dashboard was passed on to her (turn 1)" in log
    assert "lease" not in log and "August" not in log, "not a word of it in the log"


def test_a_spoken_turn_is_on_the_dashboard_too(chat):
    chat.bus.emit("llm.started", text="Who is the plumber?")
    chat.bus.emit("llm.sentence", text="Dev Okafor.")
    chat.bus.emit("llm.finished")
    assert send(chat.server, "What is his number?")[0] == 200
    turns = since(chat.server)["turns"]
    assert [(turn["n"], turn["by"], turn["asked"], turn["answer"], turn["done"]) for turn in turns] == [
        (1, "spoken", "Who is the plumber?", ["Dev Okafor."], True),
        (2, "typed", "What is his number?", [], False)]


def test_the_conversation_may_say_a_typed_answer_with_events_of_its_own(chat):
    send(chat.server, "Hello")
    chat.bus.emit("chat.started", id=1, text="Hello")
    chat.bus.emit("chat.sentence", text="Hello. What can I do for you?")
    chat.bus.emit("chat.finished")
    assert since(chat.server)["turns"][0]["answer"] == ["Hello. What can I do for you?"]
    assert since(chat.server)["turns"][0]["done"]


def test_a_typed_line_given_to_her_without_its_number_is_still_its_turn(chat):
    send(chat.server, "Hello")
    chat.bus.emit("llm.started", text="Hello")
    chat.bus.emit("llm.sentence", text="Hi.")
    chat.bus.emit("llm.finished")
    assert [(turn["by"], turn["answer"], turn["done"]) for turn in since(chat.server)["turns"]] == [("typed", ["Hi."], True)]


def test_what_the_conversation_refuses_is_said_to_the_page(chat):
    send(chat.server, "What's on my calendar?")
    chat.bus.emit("chat.refused", id=1, why="She is reading your documents. Ask again when she is done.")
    turn = since(chat.server)["turns"][0]
    assert turn["done"] and turn["refused"] == "She is reading your documents. Ask again when she is done."
    assert send(chat.server, "And now?")[0] == 200, "refused, the next one is taken"


def test_one_answer_at_a_time(chat):
    assert send(chat.server, "First")[0] == 200
    status, answer = send(chat.server, "Second")
    assert status == 409 and answer == {"error": "She is answering. Send it when she is done."}
    assert len(chat.typed) == 1
    chat.bus.emit("llm.started", text="First", typed=1)
    chat.bus.emit("llm.finished")
    chat.bus.emit("llm.started", text="Something said at the puck")
    assert send(chat.server, "Second")[0] == 409, "nor beside a spoken one"
    chat.bus.emit("llm.finished")
    assert send(chat.server, "Second")[0] == 200


def test_a_line_nothing_is_said_of_is_over_as_not_answered(chat, upload):
    now = [1000.0]
    chat.server.chat._now = lambda: now[0]
    send(chat.server, "Anyone there?")
    now[0] += upload.CHAT_WAITS_S
    turn = since(chat.server)["turns"][0]
    assert turn["done"] and turn["refused"] == "Aura did not answer."
    assert send(chat.server, "Again?")[0] == 200


@pytest.mark.parametrize("body", [json.dumps({"text": ""}), json.dumps({"text": "   "}), json.dumps({"text": 7}),
                                  json.dumps({}), json.dumps({"text": "x" * 2001}), "not json", "[]"])
def test_a_line_that_cannot_be_taken_is_refused(chat, body):
    status, _headers, _body = request(chat.server, "POST", "/chat", body=body)
    assert status in (400, 413) and chat.typed == []


def test_only_the_page_of_a_browser_that_is_let_in_may_chat(chat):
    assert request(chat.server, "POST", "/chat", body=json.dumps({"text": "hi"}),
                   headers={"Origin": "https://evil.example"})[0] == 403
    assert request(chat.server, "POST", "/chat", body=json.dumps({"text": "hi"}), password=None)[0] == 401
    assert request(chat.server, "GET", "/chat?after=0", password=None)[0] == 401
    assert request(chat.server, "GET", "/chat?after=x")[0] == 400
    assert chat.typed == []


def test_locked_nothing_is_passed_on_or_given(chat):
    chat.bus.emit("llm.started", text="Who is the plumber?")
    chat.server.pairing.she_is_locked(True)
    assert send(chat.server, "hi") == (423, {"error": "locked"})
    assert request(chat.server, "GET", "/chat?after=0")[0] == 423
    assert chat.typed == []


def test_the_turns_kept_are_the_last_ones(chat, upload, monkeypatch):
    monkeypatch.setattr(upload, "CHAT_TURNS_KEPT", 3)
    for n in range(5):
        chat.bus.emit("llm.started", text=f"question {n}")
        chat.bus.emit("llm.finished")
    assert [turn["asked"] for turn in since(chat.server)["turns"]] == ["question 2", "question 3", "question 4"]
