import socket

from tkstudio_runtime.client import IpcClient
from tkstudio_runtime.protocol import ENV_PORT, ENV_TOKEN, encode


def test_hello_send_and_receive(fake_designer):
    designer = fake_designer()
    client = IpcClient.from_env("preview", "main", {ENV_PORT: str(designer.port), ENV_TOKEN: "secret"})
    assert client is not None
    try:
        hello = designer.read(1)[0]
        assert hello["type"] == "hello"
        assert hello["token"] == "secret"
        assert hello["mode"] == "preview" and hello["form"] == "main"
        designer.conn.sendall(encode("hello.ack", 1, protocol=1) + encode("preview.reload", 2, form="main"))
        first = client.wait(5)
        second = client.wait(5)
        assert [first["type"], second["type"]] == ["hello.ack", "preview.reload"]
        assert client.poll() == []
        assert client.send("log", level="info", text="hi")
        assert designer.read(2)[1]["text"] == "hi"
        designer.conn.close()
        assert client.disconnected.wait(5)
        assert not client.send("log", level="info", text="gone")
    finally:
        client.close()
        designer.close()


def test_bad_lines_are_skipped(fake_designer, capsys):
    designer = fake_designer()
    client = IpcClient.from_env("run", "main", {ENV_PORT: str(designer.port), ENV_TOKEN: "t"})
    try:
        designer.read(1)
        designer.conn.sendall(b"not json\n" + encode("shutdown", 1))
        assert client.wait(5)["type"] == "shutdown"
        assert "bad message" in capsys.readouterr().err
    finally:
        client.close()
        designer.close()


def test_standalone_and_unreachable(capsys):
    assert IpcClient.from_env("run", "main", {}) is None
    with socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
    assert IpcClient.from_env("run", "main", {ENV_PORT: str(port)}) is None
    assert "cannot reach the designer" in capsys.readouterr().err
