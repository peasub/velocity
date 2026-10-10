"""Operations helpers: managed child-process supervision."""
from .process_supervisor import ChildSpec, ProcessSupervisor, RunningChild, SupervisorPolicy, default_spawn, iter_processes

__all__ = ["ChildSpec", "SupervisorPolicy", "RunningChild", "ProcessSupervisor", "default_spawn", "iter_processes"]
