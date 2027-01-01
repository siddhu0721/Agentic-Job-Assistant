"""Run the API while preserving the immediate socket peer for authentication."""

import argparse

import uvicorn

from api.main import create_app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run(
        create_app(uses_socket_peer=True), host=args.host, port=args.port,
        proxy_headers=False, access_log=False,
    )


if __name__ == "__main__":
    main()
