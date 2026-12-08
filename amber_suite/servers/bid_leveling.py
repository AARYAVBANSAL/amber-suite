"""Standalone MCP server for the bid_leveling specialist: python -m amber_suite.servers.bid_leveling"""
from .suite import build


def main() -> None:
    build("bid_leveling").run()


if __name__ == "__main__":
    main()
