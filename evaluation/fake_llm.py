"""Fake deterministic LLM gateway for evaluation benchmarks."""

from typing import Any

from prpilot.agent.llm import LLMGateway, T
from prpilot.mcp.gateway import ToolGateway
from prpilot.mcp.models import Principal, ToolContext


class DeterministicBenchmarkGateway(LLMGateway):
    """Deterministic implementation that hardcodes benchmark solutions."""

    async def generate_structured(
        self, prompt: str, schema: type[T], temperature: float = 0.0, **kwargs: Any
    ) -> T:
        raise NotImplementedError()

    async def generate_text(self, prompt: str, temperature: float = 0.0, **kwargs: Any) -> str:
        raise NotImplementedError()

    async def generate_implementation(
        self,
        issue_title: str,
        issue_body: str,
        tool_gateway: ToolGateway,
        context: ToolContext,
    ) -> dict[str, Any]:
        combined = f"{issue_title} {issue_body}".lower()
        tool_calls = 0

        # BM-001: Pricing discount defect
        if "bulk" not in combined:
            read_res = await tool_gateway.invoke(
                Principal.LLM_AGENT, "fs.read_file", {"path": "calculator.py"}, context
            )
            if read_res.ok and isinstance(read_res.data, str):
                orig = read_res.data
                if "return price + (price * (discount_percent / 100.0))" in orig:
                    fixed = orig.replace(
                        "return price + (price * (discount_percent / 100.0))",
                        "return price - (price * (discount_percent / 100.0))",
                    )
                    await tool_gateway.invoke(
                        Principal.LLM_AGENT,
                        "fs.edit_file",
                        {"path": "calculator.py", "content": fixed},
                        context,
                    )
                    tool_calls += 2

        # BM-002: Bulk discount feature addition
        if "bulk" in combined:
            read_res = await tool_gateway.invoke(
                Principal.LLM_AGENT, "fs.read_file", {"path": "calculator.py"}, context
            )
            if read_res.ok and isinstance(read_res.data, str):
                orig = read_res.data
                if "calculate_bulk_discount" not in orig:
                    bulk_code = (
                        "\n\n"
                        "def calculate_bulk_discount(items: list[tuple[float, int]]) -> float:\n"
                        '    """Calculate bulk discount based on total quantity tiers."""\n'
                        "    for price, qty in items:\n"
                        "        if price < 0 or qty < 0:\n"
                        '            raise ValueError("Quantity and price must be non-negative")\n'
                        "    total_qty = sum(qty for _, qty in items)\n"
                        "    grand_total = sum(price * qty for price, qty in items)\n"
                        "    if total_qty >= 10:\n"
                        "        return round(grand_total * 0.85, 2)\n"
                        "    elif total_qty >= 5:\n"
                        "        return round(grand_total * 0.90, 2)\n"
                        "    return round(grand_total, 2)\n"
                    )
                    await tool_gateway.invoke(
                        Principal.LLM_AGENT,
                        "fs.edit_file",
                        {"path": "calculator.py", "content": orig + bulk_code},
                        context,
                    )
                    tool_calls += 2

        # BM-003: Multi-currency invoice calculation
        if "currency" in combined or "invoice" in combined:
            read_res = await tool_gateway.invoke(
                Principal.LLM_AGENT, "fs.read_file", {"path": "invoice.py"}, context
            )
            if read_res.ok and isinstance(read_res.data, str):
                orig = read_res.data
                if "compute_total_in_currency" not in orig:
                    new_code = (
                        "from currency import ExchangeRateService\n" + orig + "\n"
                        "    def compute_total_in_currency(\n"
                        '        self, items: list[float], target_currency: str = "USD"\n'
                        "    ) -> float:\n"
                        '        """Compute total with tax converted to target currency."""\n'
                        "        usd_total = self.compute_total(items)\n"
                        "        service = ExchangeRateService()\n"
                        '        return service.convert(usd_total, "USD", target_currency)\n'
                    )
                    await tool_gateway.invoke(
                        Principal.LLM_AGENT,
                        "fs.edit_file",
                        {"path": "invoice.py", "content": new_code},
                        context,
                    )
                    tool_calls += 2

        # BM-004: Progressive tax tier bracket boundary
        if "tax" in combined or "bracket" in combined:
            read_res = await tool_gateway.invoke(
                Principal.LLM_AGENT, "fs.read_file", {"path": "tax.py"}, context
            )
            if read_res.ok and isinstance(read_res.data, str):
                orig = read_res.data
                fixed = orig.replace("if income < 10000.0:", "if income <= 10000.0:").replace(
                    "if income < 50000.0:", "if income <= 50000.0:"
                )
                await tool_gateway.invoke(
                    Principal.LLM_AGENT,
                    "fs.edit_file",
                    {"path": "tax.py", "content": fixed},
                    context,
                )
                tool_calls += 2

        # BM-005: Refactoring PricingEngine
        if "refactor" in combined or "pricingengine" in combined:
            read_res = await tool_gateway.invoke(
                Principal.LLM_AGENT, "fs.read_file", {"path": "pricing.py"}, context
            )
            if read_res.ok and isinstance(read_res.data, str):
                refactored = (
                    '"""Pricing calculation engine."""\n\n\n'
                    "class PricingEngine:\n"
                    "    def _apply_holiday_discount(\n"
                    "        self, price: float, is_holiday: bool\n"
                    "    ) -> float:\n"
                    "        return price * 0.85 if is_holiday else price\n\n"
                    "    def _apply_loyalty_discount(\n"
                    "        self, price: float, loyalty_tier: str\n"
                    "    ) -> float:\n"
                    "        tier = loyalty_tier.lower()\n"
                    '        if tier == "gold":\n'
                    "            return price * 0.80\n"
                    '        elif tier == "silver":\n'
                    "            return price * 0.90\n"
                    '        elif tier == "standard":\n'
                    "            return price * 1.00\n"
                    '        raise ValueError(f"Unknown loyalty tier: {loyalty_tier}")\n\n'
                    "    def calculate_final_price(\n"
                    "        self,\n"
                    "        base_price: float,\n"
                    "        is_holiday: bool = False,\n"
                    '        loyalty_tier: str = "standard",\n'
                    "    ) -> float:\n"
                    '        """Calculate final discounted price."""\n'
                    "        if base_price < 0:\n"
                    '            raise ValueError("Base price cannot be negative")\n'
                    "        price = self._apply_holiday_discount(base_price, is_holiday)\n"
                    "        price = self._apply_loyalty_discount(price, loyalty_tier)\n"
                    "        return round(price, 2)\n"
                )
                await tool_gateway.invoke(
                    Principal.LLM_AGENT,
                    "fs.edit_file",
                    {"path": "pricing.py", "content": refactored},
                    context,
                )
                tool_calls += 2

        # BM-006: User account validation
        if "validation" in combined or "username" in combined:
            read_res = await tool_gateway.invoke(
                Principal.LLM_AGENT, "fs.read_file", {"path": "account.py"}, context
            )
            if read_res.ok and isinstance(read_res.data, str):
                validated_code = (
                    '"""User account registration validation module."""\n\n\n'
                    "def validate_registration(username: str, email: str, age: int) -> bool:\n"
                    '    """Validate user registration inputs."""\n'
                    '    if "@" not in email or "." not in email:\n'
                    '        raise ValueError("Invalid email format")\n'
                    "    if not (username.isalnum() and 3 <= len(username) <= 20):\n"
                    "        raise ValueError(\n"
                    '            "Username must be alphanumeric and between 3 and 20 characters"\n'
                    "        )\n"
                    "    if not (13 <= age <= 120):\n"
                    '        raise ValueError("Age must be between 13 and 120")\n'
                    "    return True\n"
                )
                await tool_gateway.invoke(
                    Principal.LLM_AGENT,
                    "fs.edit_file",
                    {"path": "account.py", "content": validated_code},
                    context,
                )
                tool_calls += 2

        # BM-007: Test correction on billing cancellation fee
        if "billing" in combined or "cancellation" in combined:
            read_res = await tool_gateway.invoke(
                Principal.LLM_AGENT, "fs.read_file", {"path": "test_billing.py"}, context
            )
            if read_res.ok and isinstance(read_res.data, str):
                orig = read_res.data
                fixed = orig.replace(
                    "assert calculate_cancellation_fee(2, 50.0) == 10.0",
                    "assert calculate_cancellation_fee(2, 50.0) == 0.0",
                )
                if "test_cancellation_fee_negative_days_raises" not in fixed:
                    fixed += (
                        "\n\n"
                        "def test_cancellation_fee_negative_days_raises() -> None:\n"
                        '    msg = "Days active cannot be negative"\n'
                        "    with pytest.raises(ValueError, match=msg):\n"
                        "        calculate_cancellation_fee(-1, 50.0)\n"
                    )
                await tool_gateway.invoke(
                    Principal.LLM_AGENT,
                    "fs.edit_file",
                    {"path": "test_billing.py", "content": fixed},
                    context,
                )
                tool_calls += 2

        # BM-008: Cart and checkout consistency
        if "rounding" in combined or "cart" in combined:
            read_res = await tool_gateway.invoke(
                Principal.LLM_AGENT, "fs.read_file", {"path": "cart.py"}, context
            )
            if read_res.ok and isinstance(read_res.data, str):
                orig = read_res.data
                cart_fixed = (
                    '"""Shopping cart module."""\n\n\n'
                    "class Cart:\n"
                    '    """Active cart with item discounts."""\n\n'
                    "    def __init__(self) -> None:\n"
                    "        self.items: list[tuple[float, float]] = []\n\n"
                    "    def add_item(self, price: float, discount_ratio: float = 0.0) -> None:\n"
                    "        self.items.append((price, discount_ratio))\n\n"
                    "    def calculate_discounted_total(self) -> float:\n"
                    '        """Calculate total discounted price."""\n'
                    "        total = sum(price * (1.0 - d) for price, d in self.items)\n"
                    "        return round(total, 2)\n"
                )
                await tool_gateway.invoke(
                    Principal.LLM_AGENT,
                    "fs.edit_file",
                    {"path": "cart.py", "content": cart_fixed},
                    context,
                )
                tool_calls += 2

        # BM-009: Defensive handling in stats
        if "stats" in combined or "empty" in combined or "mean" in combined:
            read_res = await tool_gateway.invoke(
                Principal.LLM_AGENT, "fs.read_file", {"path": "stats.py"}, context
            )
            if read_res.ok and isinstance(read_res.data, str):
                stats_fixed = (
                    '"""Statistical calculation module."""\n\n\n'
                    "def calculate_mean(values: list[float]) -> float:\n"
                    '    """Calculate arithmetic mean of a list of numbers."""\n'
                    "    if not values:\n"
                    '        raise ValueError("Dataset cannot be empty")\n'
                    "    for v in values:\n"
                    "        if v is None or not isinstance(v, (int, float)):\n"
                    '            raise TypeError("All elements must be numeric")\n'
                    "    return sum(values) / len(values)\n\n\n"
                    "def calculate_median(values: list[float]) -> float:\n"
                    '    """Calculate median of a list of numbers."""\n'
                    "    if len(values) == 0:\n"
                    '        raise ValueError("Dataset cannot be empty")\n'
                    "    for v in values:\n"
                    "        if v is None or not isinstance(v, (int, float)):\n"
                    '            raise TypeError("All elements must be numeric")\n'
                    "    sorted_vals = sorted(values)\n"
                    "    n = len(sorted_vals)\n"
                    "    mid = n // 2\n"
                    "    if n % 2 == 1:\n"
                    "        return float(sorted_vals[mid])\n"
                    "    else:\n"
                    "        return float((sorted_vals[mid - 1] + sorted_vals[mid]) / 2.0)\n"
                )
                await tool_gateway.invoke(
                    Principal.LLM_AGENT,
                    "fs.edit_file",
                    {"path": "stats.py", "content": stats_fixed},
                    context,
                )
                tool_calls += 2

        # BM-010: Security path traversal defense
        if "traversal" in combined or "export" in combined:
            read_res = await tool_gateway.invoke(
                Principal.LLM_AGENT, "fs.read_file", {"path": "file_exporter.py"}, context
            )
            if read_res.ok and isinstance(read_res.data, str):
                exporter_fixed = (
                    '"""Data export utility module with defensive path handling."""\n\n'
                    "from pathlib import Path\n\n\n"
                    "class FileExporter:\n"
                    '    """Exports structured data to disk within a configured directory."""\n\n'
                    '    def __init__(self, export_dir: str = "exports") -> None:\n'
                    "        self.export_dir = Path(export_dir)\n\n"
                    "    def export_text(self, filename: str, content: str) -> Path:\n"
                    '        """Export text content safely within export directory."""\n'
                    "        resolved_base = self.export_dir.resolve()\n"
                    "        target = (self.export_dir / filename).resolve()\n"
                    "        is_inside = target.is_relative_to(resolved_base)\n"
                    "        if not is_inside or target == resolved_base:\n"
                    '            raise PermissionError("Path traversal attempt detected")\n'
                    "        target.parent.mkdir(parents=True, exist_ok=True)\n"
                    '        target.write_text(content, encoding="utf-8")\n'
                    "        return target\n"
                )
                await tool_gateway.invoke(
                    Principal.LLM_AGENT,
                    "fs.edit_file",
                    {"path": "file_exporter.py", "content": exporter_fixed},
                    context,
                )
                tool_calls += 2

        return {
            "token_usage": 0,
            "cost": 0.0,
            "provider": "deterministic",
            "model": "fake-llm",
            "tool_calls": tool_calls,
        }
