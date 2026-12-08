"""Standalone MCP server for the compliance specialist: python -m amber_suite.servers.compliance"""
from .suite import build


def main() -> None:
    build("compliance").run()


if __name__ == "__main__":
    main()
