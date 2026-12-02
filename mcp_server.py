"""
MCP server — lets an AI agent (Muse and compatible clients) use the bot
as native tools, the same surface as agent_cli.py.

Run:  python mcp_server.py        (stdio transport)
Tools:
  list_strategies     the 500+ strategy library, counted
  ensemble_vote       full vote breakdown for a candle CSV
  analyse             ensemble signal for a candle CSV, or null
  get_account         paper account (live only under the same triple gate)
  get_positions
  open_trade          risk-sized, halt-respecting, paper by default
  close_trade
  halt_bot / resume_bot
Safety: identical gates to agent_cli.py — paper by default, halts are
respected, sizing comes from the RiskManager. See AGENT.md.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:  # mcp >= 2.0 renamed FastMCP to MCPServer
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

import agent_cli as cli

mcp = _Server("qwen-trading-bot")


class _Args:
    def __init__(self, **kw):
        self.__dict__.update(kw)
        self.confirm_live = False
        self.confirm = None
        self.n = 20


@mcp.tool()
async def list_strategies() -> dict:
    """Count and list the strategy families in the ensemble library."""
    return await cli.amain(_Args(command="strategies"))


@mcp.tool()
async def ensemble_vote(candles_csv_path: str) -> dict:
    """Full ensemble vote breakdown for candles in a CSV file."""
    return await cli.amain(_Args(command="vote", candles=candles_csv_path, symbol="EURUSD"))


@mcp.tool()
async def analyse(symbol: str, candles_csv_path: str) -> dict:
    """Run the 500+ strategy ensemble. Returns a validated signal or null."""
    return await cli.amain(_Args(command="analyse", candles=candles_csv_path, symbol=symbol))


@mcp.tool()
async def get_account() -> dict:
    """Current account balance/equity (paper unless live is fully gated on)."""
    return await cli.amain(_Args(command="account"))


@mcp.tool()
async def get_positions() -> dict:
    """Open positions."""
    return await cli.amain(_Args(command="positions"))


@mcp.tool()
async def open_trade(symbol: str, side: str, price: float, sl: float, tp: float,
                     lots: float = 0) -> dict:
    """Open a trade. side is buy|sell. If lots is 0 the RiskManager sizes it.
    Refused automatically when the bot is halted or the SL/TP geometry is invalid."""
    return await cli.amain(_Args(command="open", symbol=symbol, side=side, price=price,
                                 sl=sl, tp=tp, lots=lots or None))


@mcp.tool()
async def close_trade(position_id: int) -> dict:
    """Close an open position by id."""
    return await cli.amain(_Args(command="close", id=position_id))


@mcp.tool()
async def halt_bot() -> dict:
    """Halt all new trading until resumed."""
    return await cli.amain(_Args(command="halt"))


@mcp.tool()
async def resume_bot() -> dict:
    """Resume trading after a halt."""
    return await cli.amain(_Args(command="resume"))


if __name__ == "__main__":
    mcp.run()
