"""The relay program itself: Ctrl+C ends it, and a second one does not start."""
import os
import signal
import socket
import subprocess
import sys
import threading
import time

from mcp.server import MCPServer


def relay_service():
    s = MCPServer("relay")

    @s.tool()
    def endpoint_inbox_next(wait_s: int) -> dict:
        return {"item": None}

    with socket.socket() as k:
        k.bind(("127.0.0.1", 0))
        port = k.getsockname()[1]
    threading.Thread(target=lambda: s.run("streamable-http", port=port), daemon=True).start()
    return f"http://127.0.0.1:{port}/mcp"


def start(url, home):
    env = {**os.environ, "SIMHOURS_OPERATOR_RELAY_KEY": "test", "SIMHOURS_RELAY_URL": url, "HOME": str(home), "PYTHONUNBUFFERED": "1"}
    return subprocess.Popen([sys.executable, "-m", "simhours.relay", "--look-only"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def test_ctrl_c_ends_it_and_a_second_one_does_not_start(tmp_path):
    url = relay_service()
    one = start(url, tmp_path)
    try:
        for line in one.stdout:
            if "connected to" in line:
                break
        two = start(url, tmp_path)
        said, _ = two.communicate(timeout=20)
        assert two.returncode == 1 and f"kill -9 {one.pid}" in said
        assert one.poll() is None, "the first one goes on"
        time.sleep(1)
        one.send_signal(signal.SIGINT)
        assert one.wait(5) == 0 and "RELAY STOPPED" in one.stdout.read()
    finally:
        one.kill()
