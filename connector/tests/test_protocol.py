import pytest

from agentrator_connector.protocol import Envelope, cmd_subject, events_subject, is_valid_agent_id, make_agent_id


def test_envelope_roundtrip():
    env = Envelope(type="dispatch", agent_id="a1", payload={"task_id": "t"}, command_id="c")
    again = Envelope.decode(env.encode())
    assert again == env


@pytest.mark.parametrize("bad", ["", "a.b", "a b", "x" * 65, "a*", "a>"])
def test_rejects_subject_unsafe_ids(bad):
    assert not is_valid_agent_id(bad)
    with pytest.raises(ValueError):
        cmd_subject(bad)


def test_make_agent_id_is_subject_safe():
    aid = make_agent_id("my.laptop", "Project X", "w1:p2")
    assert is_valid_agent_id(aid)
    assert events_subject(aid) == f"agentrator.agents.{aid}.events"
