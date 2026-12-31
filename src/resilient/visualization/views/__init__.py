"""Page view modules for the RESILIENT V2 Streamlit dashboard."""

from resilient.visualization.views.comm_network import render_comm_network
from resilient.visualization.views.diagnostics import render_diagnostics
from resilient.visualization.views.experiments_page import render_experiments_page
from resilient.visualization.views.failure_detection import render_failure_detection
from resilient.visualization.views.mission_control import render_mission_control
from resilient.visualization.views.recovery_ops import render_recovery_ops
from resilient.visualization.views.research_analytics import render_research_analytics
from resilient.visualization.views.robot_fleet import render_robot_fleet
from resilient.visualization.views.simulation_page import render_simulation_page
from resilient.visualization.views.task_management import render_task_management

__all__ = [
    "render_comm_network",
    "render_diagnostics",
    "render_experiments_page",
    "render_failure_detection",
    "render_mission_control",
    "render_recovery_ops",
    "render_research_analytics",
    "render_robot_fleet",
    "render_simulation_page",
    "render_task_management",
]

