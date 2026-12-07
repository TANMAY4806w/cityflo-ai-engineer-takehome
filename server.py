"""Cityflo Ops MCP Server."""

import os
from pathlib import Path
try:
    from mcp.server.fastmcp import FastMCP
except ModuleNotFoundError:
    from mcp.server.mcpserver import MCPServer as FastMCP
import ops_engine

mcp = FastMCP("cityflo-ops")


def _data_dir() -> Path:
    return Path(os.environ.get("CITYFLO_DATA_DIR", Path(__file__).parent / "data"))


@mcp.tool()
def audit_data_quality() -> dict:
    """Audit trips.csv for unparseable timestamps, negative pre-departure pings, and timezone fixes."""
    return ops_engine.audit_data_quality(_data_dir())


@mcp.tool()
def get_route_verdicts(
    late_threshold_min: float = 3.0,
    apply_rec114: bool = True,
    respect_effective_date: bool = False,
) -> dict:
    """Rank all routes by median/mean lateness, flag LATE routes, worst 3, and single-day spikes."""
    return ops_engine.get_route_verdicts(
        _data_dir(),
        late_threshold_min=late_threshold_min,
        apply_rec114=apply_rec114,
        respect_effective_date=respect_effective_date,
    )


@mcp.tool()
def inspect_route(route: str, apply_rec114: bool = True) -> dict:
    """Drill down into a route's daily breakdown, top 5 worst trips, and dropped anomalies."""
    return ops_engine.inspect_route(_data_dir(), route=route, apply_rec114=apply_rec114)


@mcp.tool()
def search_ops_log(keyword: str = "") -> dict:
    """Search ops_log.txt for matching operational log lines."""
    return ops_engine.search_ops_log(_data_dir(), keyword=keyword)


if __name__ == "__main__":
    mcp.run()
