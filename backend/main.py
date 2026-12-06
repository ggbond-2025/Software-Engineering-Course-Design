from backend.api.app import app


if __name__ == "__main__":
    import os

    import uvicorn

    # All service I/O uses sockets. SelectorEventLoop also closes reset browser
    # connections reliably on Windows during WebSocket shutdown.
    uvicorn.run(
        app,
        host=os.environ.get("SMART_HOME_HOST", "127.0.0.1"),
        port=int(os.environ.get("SMART_HOME_PORT", "8000")),
        loop="asyncio:SelectorEventLoop",
        timeout_graceful_shutdown=5,
    )
