"""Same-period calculation graph with cycle and unit validation."""

from collections.abc import Callable
from dataclasses import dataclass

from ..errors import CycleError, UnitMismatchError
from ..units import Quantity


@dataclass(frozen=True)
class GraphInput:
    """Input quantity in a calculation graph."""

    quantity: Quantity


@dataclass(frozen=True)
class GraphNode:
    """Computed node in a calculation graph."""

    dependencies: tuple[str, ...]
    unit: str
    compute: Callable[[dict[str, Quantity]], Quantity]


class CalculationGraph:
    """Directed acyclic graph of deterministic calculations."""

    def __init__(self) -> None:
        self._inputs: dict[str, GraphInput] = {}
        self._nodes: dict[str, GraphNode] = {}

    def add_input(self, name: str, quantity: Quantity, expected_unit: str | None = None) -> None:
        """Add a typed input to the calculation graph."""
        if name in self._inputs or name in self._nodes:
            raise ValueError(f"duplicate graph key: {name}")
        if expected_unit is not None:
            quantity = quantity.converted(expected_unit)
        self._inputs[name] = GraphInput(quantity=quantity)

    def add_node(
        self,
        name: str,
        unit: str,
        dependencies: tuple[str, ...],
        compute: Callable[[dict[str, Quantity]], Quantity],
    ) -> None:
        """Add a computed node with dependencies to the graph."""
        if name in self._inputs or name in self._nodes:
            raise ValueError(f"duplicate graph key: {name}")
        self._nodes[name] = GraphNode(dependencies=dependencies, unit=unit, compute=compute)

    def _topological_order(self) -> list[str]:
        order: list[str] = []
        state: dict[str, int] = {}
        stack: list[str] = []

        def visit(name: str) -> None:
            if name not in self._inputs and name not in self._nodes:
                raise UnitMismatchError(f"missing graph dependency: {name}")
            status = state.get(name, 0)
            if status == 2:
                return
            if status == 1:
                start = stack.index(name)
                cycle = tuple([*stack[start:], name])
                raise CycleError(cycle)
            state[name] = 1
            stack.append(name)
            if name in self._nodes:
                for dependency in self._nodes[name].dependencies:
                    visit(dependency)
            stack.pop()
            state[name] = 2
            order.append(name)

        for name in list(self._inputs) + list(self._nodes):
            visit(name)
        return order

    def evaluate(self) -> dict[str, Quantity]:
        """Evaluate the graph in dependency order."""
        results: dict[str, Quantity] = {}
        for name in self._topological_order():
            if name in self._inputs:
                results[name] = self._inputs[name].quantity
                continue
            node = self._nodes[name]
            deps = {dep: results[dep] for dep in node.dependencies}
            produced = node.compute(deps)
            if not isinstance(produced, Quantity):
                raise UnitMismatchError(f"node {name!r} did not return a Quantity")
            results[name] = produced.converted(node.unit)
        return results
