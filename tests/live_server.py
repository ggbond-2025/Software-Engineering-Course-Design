"""浏览器验收专用进程。用独立数据库和回环端口，关闭标准输入即可正常停机。"""

import os
import socket
import sys
import threading

import uvicorn


def main():
    server = uvicorn.Server(
        uvicorn.Config(
            "backend.main:app",
            log_level="warning",
            loop="asyncio:SelectorEventLoop",
            timeout_graceful_shutdown=3,
        )
    )

    def stop():
        sys.stdin.readline()
        server.should_exit = True

    threading.Thread(target=stop, daemon=True).start()
    with socket.socket() as sock:
        sock.bind((os.environ.get("SMART_HOME_TEST_HOST", "127.0.0.1"), int(sys.argv[1])))
        print(sock.getsockname()[1], flush=True)
        server.run(sockets=[sock])


if __name__ == "__main__":
    main()
