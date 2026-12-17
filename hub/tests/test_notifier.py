import httpx

from agentrator_hub.notifier import Notifier


async def test_blocked_and_done_notify_but_working_does_not():
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append((request.headers["Title"], request.headers["Priority"], request.content.decode()))
        return httpx.Response(200)

    n = Notifier("https://ntfy.example/agents", client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    agent = {"id": "a", "name": "Claude", "project": "X", "machine": "box"}
    await n.on_state(agent, "working", None)
    await n.on_state(agent, "blocked", "approve rm -rf?")
    await n.on_state(agent, "done", None)
    await n.close()
    assert sent == [("Claude needs you", "high", "approve rm -rf?"), ("Claude finished", "default", "X · box")]


async def test_disabled_and_failures_are_silent():
    await Notifier(None).on_state({"id": "a"}, "done", None)

    def boom(request):
        return httpx.Response(500)

    n = Notifier("https://ntfy.example/t", client=httpx.AsyncClient(transport=httpx.MockTransport(boom)))
    await n.send("t", "b")  # must not raise
    await n.close()
