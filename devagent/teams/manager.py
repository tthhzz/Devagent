# 来源：公众号@小林coding
# 后端八股网站：xiaolincoding.com
# Agent网站：xiaolinnote.com
# 简历模版：jianli.xiaolinnote.com
from __future__ import annotations

import json
import logging
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from devagent.teams.backend_detect import BackendDetectionError, detect_backend
from devagent.teams.mailbox import Mailbox, create_message
from devagent.teams.models import (
    AgentTeam,
    BackendType,
    TeammateInfo,
    resolve_team_dir,
    unique_team_name,
)
from devagent.teams.progress import TeammateProgress
from devagent.teams.registry import AgentNameRegistry
from devagent.teams.shared_task import SharedTaskStore
from devagent.teams.spawn_inprocess import InProcessTeammateHandle

if TYPE_CHECKING:
    from devagent.agent import Agent

log = logging.getLogger(__name__)


class TeamError(Exception):
    pass


class TeamManager:
    def __init__(self, worktree_manager: Any = None, trace_manager: Any = None) -> None:
        self._teams: dict[str, AgentTeam] = {}
        self._task_stores: dict[str, SharedTaskStore] = {}
        self._mailboxes: dict[str, Mailbox] = {}
        self._inprocess_handles: dict[str, InProcessTeammateHandle] = {}
        self._pane_ids: dict[str, str] = {}  # agent_id -> pane_id (tmux/iterm2)
        self._detected_backend: BackendType | None = None
        self._worktree_manager = worktree_manager
        self._trace_manager = trace_manager
        self._teammate_team_map: dict[str, str] = {}  # agent_id -> team_name
        repo_root = getattr(worktree_manager, "repo_root", ".")
        self._repo_root = str(Path(repo_root).resolve())
        self._audit_root = Path(repo_root) / ".devagent" / "runs"
        self._retry_callback: Any = None
        self._task_cancel_callback: Any = None
        self._discover_existing_teams()

    def _discover_existing_teams(self) -> None:
        base = Path.home() / ".devagent" / "teams"
        if not base.exists():
            return
        for config_path in base.glob("*/config.json"):
            try:
                team = AgentTeam.load(str(config_path))
            except (OSError, ValueError, json.JSONDecodeError):
                continue
            if not team.repo_root or str(Path(team.repo_root).resolve()).lower() != self._repo_root.lower():
                continue
            self._teams[team.name] = team
            AgentNameRegistry.instance().register("lead", team.lead_agent_id)
            for existing_member in team.members:
                self._teammate_team_map[existing_member.agent_id] = team.name
                AgentNameRegistry.instance().register(existing_member.name, existing_member.agent_id)
            changed = False
            for member in team.members:
                if member.backend_type == BackendType.IN_PROCESS.value and member.status in {"running", "idle"}:
                    member.is_active = False
                    member.status = "interrupted"
                    member.last_error = "Host process ended before teammate completion"
                    member.updated_at = datetime.now(timezone.utc).isoformat()
                    changed = True
                    self.record_event(team.name, "member_interrupted", member=member.name, agent_id=member.agent_id)
            if changed:
                team.save()

    def record_event(self, team_name: str, event: str, **data: Any) -> None:
        path = self._audit_root / team_name / "events.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "team": team_name,
            "event": event,
            **data,
        }
        with path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(payload, ensure_ascii=False, default=str) + "\n")
            file.flush()

    def set_retry_callback(self, callback: Any) -> None:
        self._retry_callback = callback

    def set_task_cancel_callback(self, callback: Any) -> None:
        self._task_cancel_callback = callback

    async def auto_retry_interrupted(self, max_retries: int = 1) -> list[str]:
        retried: list[str] = []
        if self._retry_callback is None:
            return retried
        for team in list(self._teams.values()):
            for member in list(team.members):
                if member.status != "interrupted" or member.retry_count >= max_retries:
                    continue
                if not member.prompt or not Path(member.worktree_path).exists():
                    continue
                member.retry_count += 1
                member.updated_at = datetime.now(timezone.utc).isoformat()
                team.save()
                self.record_event(team.name, "member_retry_requested", member=member.name, retry_count=member.retry_count)
                try:
                    result = await self._retry_callback(team.name, member)
                    if getattr(result, "is_error", False):
                        raise TeamError(getattr(result, "output", "retry failed"))
                    retried.append(f"{team.name}/{member.name}")
                    self.record_event(
                        team.name,
                        "member_retry_started",
                        member=member.name,
                        retry_count=member.retry_count,
                        result=getattr(result, "output", ""),
                    )
                except Exception as exc:
                    member.status = "failed"
                    member.last_error = str(exc)
                    team.save()
                    self.record_event(team.name, "member_retry_failed", member=member.name, error=str(exc))
        return retried

    def detect_backend(
        self,
        teammate_mode: str = "",
        is_interactive: bool = True,
    ) -> BackendType:
        if self._detected_backend is None:
            self._detected_backend = detect_backend(teammate_mode, is_interactive)
        return self._detected_backend


    def create_team(
        self,
        name: str,
        lead_agent_id: str,
        description: str = "",
        teammate_mode: str = "",
        is_interactive: bool = True,
    ) -> AgentTeam:
        backend = self.detect_backend(teammate_mode, is_interactive)
        slug = unique_team_name(name)
        team_dir = resolve_team_dir(slug)
        team_dir.mkdir(parents=True, exist_ok=True)

        config_path = str(team_dir / "config.json")
        team = AgentTeam(
            name=slug,
            lead_agent_id=lead_agent_id,
            config_path=config_path,
            description=description,
            repo_root=self._repo_root,
        )
        team.save()

        task_store = SharedTaskStore(team_dir / "tasks.json")
        task_store.init_empty()

        mailbox_dir = team_dir / "mailbox"
        mailbox_dir.mkdir(parents=True, exist_ok=True)
        mailbox = Mailbox(mailbox_dir)

        self._teams[slug] = team
        self._task_stores[slug] = task_store
        self._mailboxes[slug] = mailbox
        AgentNameRegistry.instance().register("lead", lead_agent_id)

        self.record_event(slug, "team_created", lead_agent_id=lead_agent_id, backend=backend.value, description=description)

        log.info("Created team '%s' at %s (backend=%s)", slug, team_dir, backend.value)
        return team


    def get_team(self, name: str) -> AgentTeam | None:
        if name in self._teams:
            return self._teams[name]
        team_dir = resolve_team_dir(name)
        config_path = team_dir / "config.json"
        if config_path.exists():
            team = AgentTeam.load(str(config_path))
            self._teams[name] = team
            return team
        return None

    def get_task_store(self, team_name: str) -> SharedTaskStore | None:
        if team_name in self._task_stores:
            return self._task_stores[team_name]
        team_dir = resolve_team_dir(team_name)
        tasks_path = team_dir / "tasks.json"
        if tasks_path.exists():
            store = SharedTaskStore(tasks_path)
            self._task_stores[team_name] = store
            return store
        return None

    def get_mailbox(self, team_name: str) -> Mailbox | None:
        if team_name in self._mailboxes:
            return self._mailboxes[team_name]
        team_dir = resolve_team_dir(team_name)
        mailbox_dir = team_dir / "mailbox"
        if mailbox_dir.exists():
            mailbox = Mailbox(mailbox_dir)
            self._mailboxes[team_name] = mailbox
            return mailbox
        return None

    def register_member(
        self,
        team_name: str,
        member: TeammateInfo,
    ) -> None:
        team = self.get_team(team_name)
        if team is None:
            raise TeamError(f"Team '{team_name}' not found")
        team.add_member(member)
        team.save()

        AgentNameRegistry.instance().register(member.name, member.agent_id)
        self._teammate_team_map[member.agent_id] = team_name
        self.record_event(team_name, "member_registered", **member.to_dict())
        log.info("Registered member '%s' (agent=%s) in team '%s'", member.name, member.agent_id, team_name)

    def set_member_idle(self, team_name: str, member_name: str) -> None:
        team = self.get_team(team_name)
        if team is None:
            return
        team.set_member_active(member_name, False)
        member = team.get_member(member_name)
        if member:
            member.status = "idle"
        team.save()
        self.record_event(team_name, "member_idle", member=member_name)

        mailbox = self.get_mailbox(team_name)
        if mailbox:
            msg = create_message(
                from_agent=member_name,
                to_agent=team.lead_agent_id,
                content=f"Teammate '{member_name}' is now idle (run_to_completion finished).",
                summary=f"{member_name} idle",
                message_type="text",
            )
            mailbox.write(team.lead_agent_id, msg)

    def register_inprocess_handle(self, agent_id: str, handle: InProcessTeammateHandle) -> None:
        self._inprocess_handles[agent_id] = handle

    def stop_member(self, team_name: str, member_name: str) -> bool:
        team = self.get_team(team_name)
        member = team.get_member(member_name) if team else None
        if member is None:
            return False
        handle = self._inprocess_handles.get(member.agent_id)
        if handle and not handle.done:
            handle.cancel()
        if member.task_id and self._task_cancel_callback:
            self._task_cancel_callback(member.task_id)
        self.update_member(team_name, member.name, status="cancelled", is_active=False, last_error="Stopped by lead")
        return True

    def update_member(self, team_name: str, member_name: str, **changes: Any) -> TeammateInfo | None:
        team = self.get_team(team_name)
        if team is None:
            return None
        member = team.get_member(member_name)
        if member is None:
            return None
        for key, value in changes.items():
            if hasattr(member, key):
                setattr(member, key, value)
        member.updated_at = datetime.now(timezone.utc).isoformat()
        team.save()
        self.record_event(team_name, "member_updated", member=member_name, changes=changes)
        return member

    def finish_member(self, agent_id: str, status: str, error: str = "") -> None:
        team_name = self.get_team_for_teammate(agent_id)
        if not team_name:
            return
        team = self.get_team(team_name)
        member = next((m for m in team.members if m.agent_id == agent_id), None) if team else None
        if not member:
            return
        final_status = "idle" if status == "completed" else status
        self.update_member(team_name, member.name, status=final_status, is_active=False, last_error=error)
        self._validate_member_worktree(team_name, member)

    def _validate_member_worktree(self, team_name: str, member: TeammateInfo) -> None:
        path = Path(member.worktree_path)
        if not path.exists():
            self.update_member(team_name, member.name, status="failed", last_error="Assigned worktree no longer exists")
            return
        try:
            top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=path, capture_output=True, text=True, timeout=10)
            branch = subprocess.run(["git", "branch", "--show-current"], cwd=path, capture_output=True, text=True, timeout=10)
            head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, capture_output=True, text=True, timeout=10)
        except Exception as exc:
            self.update_member(team_name, member.name, status="failed", last_error=f"Worktree validation failed: {exc}")
            return
        actual_top = str(Path(top.stdout.strip()).resolve()) if top.returncode == 0 else ""
        expected_top = str(path.resolve())
        actual_branch = branch.stdout.strip()
        actual_head = head.stdout.strip()
        if actual_top.lower() != expected_top.lower() or (member.branch and actual_branch != member.branch):
            self.update_member(
                team_name,
                member.name,
                status="failed",
                last_error=f"Worktree ownership violation: top={actual_top}, branch={actual_branch}, expected={expected_top}/{member.branch}",
            )
            return
        self.update_member(team_name, member.name, head_commit=actual_head)
        self.record_event(team_name, "worktree_validated", member=member.name, path=actual_top, branch=actual_branch, head=actual_head)

    def register_pane_id(self, agent_id: str, pane_id: str) -> None:
        self._pane_ids[agent_id] = pane_id


    def get_pane_id(self, agent_id: str) -> str | None:
        return self._pane_ids.get(agent_id)

    def delete_team(self, team_name: str) -> None:
        team = self.get_team(team_name)
        if team is None:
            raise TeamError(f"Team '{team_name}' not found")

        active = [m for m in team.members if m.is_active is not False]
        if active:
            names = ", ".join(m.name for m in active)
            raise TeamError(f"Cannot delete team: active members: {names}")

        for member in list(team.members):
            AgentNameRegistry.instance().unregister(member.name)

            handle = self._inprocess_handles.pop(member.agent_id, None)
            if handle and not handle.done:
                handle.cancel()

            pane_id = self._pane_ids.pop(member.agent_id, None)
            if pane_id:
                self._kill_pane(pane_id, member.backend_type)

            if member.worktree_path:
                self._cleanup_worktree(member.worktree_path)

            if self._trace_manager:
                self._trace_manager.remove(member.agent_id)

        self._archive_team(team_name, team)
        mailbox = self.get_mailbox(team_name)
        if mailbox:
            mailbox.cleanup_all()

        team_dir = resolve_team_dir(team_name)
        self._remove_dir(team_dir)

        self._teams.pop(team_name, None)
        self._task_stores.pop(team_name, None)
        self._mailboxes.pop(team_name, None)

        log.info("Deleted team '%s'", team_name)

    def _archive_team(self, team_name: str, team: AgentTeam) -> None:
        archive = self._audit_root / team_name / "team-final.json"
        archive.parent.mkdir(parents=True, exist_ok=True)
        archive.write_text(json.dumps(team.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        source = resolve_team_dir(team_name)
        evidence = self._audit_root / team_name / "team-state"
        if source.exists():
            if evidence.exists():
                shutil.rmtree(evidence)
            shutil.copytree(source, evidence)
        self.record_event(team_name, "team_archived")

    def list_teams(self) -> list[str]:
        return list(self._teams.keys())

    def get_team_for_teammate(self, agent_id: str) -> str | None:
        if agent_id in self._teammate_team_map:
            return self._teammate_team_map[agent_id]
        for name, team in self._teams.items():
            for m in team.members:
                if m.agent_id == agent_id:
                    return name
        return None


    def drain_lead_mailbox(self) -> list[str]:
        notes: list[str] = []
        for team_name in list(self._teams.keys()):
            team = self.get_team(team_name)
            if team is None:
                continue
            mailbox = self.get_mailbox(team_name)
            if mailbox is None:
                continue
            msgs = mailbox.consume(team.lead_agent_id)
            if not msgs:
                continue
            parts = [f'<team-notification team="{team_name}">']
            for m in msgs:
                parts.append(f"from={m.from_agent}: {m.content}")
            parts.append("</team-notification>")
            notes.append("\n".join(parts))
        return notes

    def get_all_teammate_progress(self) -> list[TeammateProgress]:
        """Collect progress objects attached to every registered teammate."""
        results: list[TeammateProgress] = []
        for team in self._teams.values():
            for member in team.members:
                if hasattr(member, "progress") and member.progress is not None:
                    results.append(member.progress)
        return results

    def on_teammate_completed(self, agent_id: str) -> None:
        team_name = self.get_team_for_teammate(agent_id)
        if team_name is None:
            return
        team = self.get_team(team_name)
        if team is None:
            return
        member = next((m for m in team.members if m.agent_id == agent_id), None)
        if member:
            self.set_member_idle(team_name, member.name)


    def _kill_pane(self, pane_id: str, backend_type: str) -> None:
        try:
            if backend_type == BackendType.TMUX.value:
                from devagent.teams.spawn_tmux import kill_pane
                kill_pane(pane_id)
        except Exception as e:
            log.warning("Failed to kill pane %s: %s", pane_id, e)

    def _cleanup_worktree(self, worktree_path: str) -> None:
        import subprocess
        try:
            subprocess.run(
                ["git", "worktree", "remove", worktree_path, "--force"],
                capture_output=True, timeout=10,
            )
        except Exception as e:
            log.warning("git worktree remove failed for %s: %s", worktree_path, e)
            import shutil
            try:
                if Path(worktree_path).exists():
                    shutil.rmtree(worktree_path, ignore_errors=True)
            except Exception:
                pass

    def _remove_dir(self, path: Path) -> None:
        import shutil
        try:
            if path.exists():
                shutil.rmtree(path, ignore_errors=True)
        except Exception as e:
            log.warning("Failed to remove directory %s: %s", path, e)
