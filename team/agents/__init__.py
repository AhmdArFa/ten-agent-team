from .brain import Accountant, ProjectManager, Researcher, Reviewer
from .makers import Artist3D, Designer, Hands, VideoEditor
from .ops import Remote, Supervisor

AGENT_CLASSES = [
    Designer, VideoEditor, Artist3D, Researcher, ProjectManager,
    Reviewer, Accountant, Hands, Supervisor, Remote,
]


def build_agents() -> dict:
    agents = {}
    for cls in AGENT_CLASSES:
        agent = cls()
        agents[agent.contract.name] = agent
    return agents
