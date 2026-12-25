"""Light comparison policy for the single-drone final evaluation."""

from dronepy.planner.function_calls import FunctionPlanner


class LightFlightValidator(FunctionPlanner):
    """Keep the historical mode name while enforcing complete request coverage."""
