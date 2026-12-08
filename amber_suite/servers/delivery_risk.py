"""Standalone MCP server for the delivery_risk specialist: python -m amber_suite.servers.delivery_risk"""
from .suite import build


def main() -> None:
    build("delivery_risk").run()


if __name__ == "__main__":
    main()
