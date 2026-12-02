import asyncio
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional
import logging

from app.config import settings

logger = logging.getLogger("scheduler.executor")
IS_WINDOWS = platform.system().lower() == "windows"


def find_powershell_executable() -> Optional[str]:
    """Detect available PowerShell executable (pwsh or powershell)."""
    if settings.POWERSHELL_PATH and os.path.exists(settings.POWERSHELL_PATH):
        return settings.POWERSHELL_PATH

    # Prefer PowerShell 7+ (pwsh) if installed, fallback to Windows PowerShell
    candidates = ["pwsh", "powershell"] if IS_WINDOWS else ["pwsh"]
    for candidate in candidates:
        path = shutil.which(candidate)
        if path:
            return path

    if IS_WINDOWS:
        win_ps = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        if os.path.exists(win_ps):
            return win_ps
    return None


class ExecutionResult:
    def __init__(self):
        self.exit_code: Optional[int] = None
        self.stdout: str = ""
        self.stderr: str = ""
        self.started_at: Optional[datetime] = None
        self.finished_at: Optional[datetime] = None
        self.duration_seconds: float = 0.0
        self.status: str = "queued"
        self.error_message: Optional[str] = None


async def run_script(
    script_type: str,
    script_path: Optional[str] = None,
    script_content: Optional[str] = None,
    arguments: Optional[List[str]] = None,
    working_dir: Optional[str] = None,
    env_vars: Optional[Dict[str, str]] = None,
    timeout_seconds: int = 3600
) -> ExecutionResult:
    """
    Executes a script of type 'powershell', 'batch', 'python', or 'shell'.
    Captures stdout, stderr, exit code, and handles timeout & process termination.
    """
    result = ExecutionResult()
    result.started_at = datetime.now(timezone.utc)
    result.status = "running"
    temp_script_path: Optional[Path] = None

    try:
        # Resolve working directory
        if working_dir and os.path.exists(working_dir):
            cwd = working_dir
        else:
            cwd = str(settings.SCRIPTS_DIR)

        # Prepare environment
        execution_env = os.environ.copy()
        if env_vars:
            execution_env.update(env_vars)

        # Prepare script file
        target_script = ""
        if script_path:
            p = Path(script_path)
            if not p.is_absolute():
                p = settings.SCRIPTS_DIR / p
            if not p.exists():
                raise FileNotFoundError(f"Script file not found: {p}")
            target_script = str(p.resolve())
        elif script_content:
            # Inline script - write to temporary file
            suffix_map = {
                "powershell": ".ps1",
                "batch": ".bat",
                "python": ".py",
                "shell": ".sh"
            }
            suffix = suffix_map.get(script_type.lower(), ".txt")
            temp_file = tempfile.NamedTemporaryFile(
                mode="w",
                suffix=suffix,
                dir=settings.TEMP_DIR,
                delete=False,
                encoding="utf-8"
            )
            temp_file.write(script_content)
            temp_file.flush()
            temp_file.close()
            temp_script_path = Path(temp_file.name)
            target_script = str(temp_script_path.resolve())
        else:
            raise ValueError("Either script_path or script_content must be provided.")

        args_list = arguments or []

        # Determine command invocation based on script_type
        script_type_lower = script_type.lower()
        cmd: List[str] = []

        if script_type_lower == "powershell":
            ps_exe = find_powershell_executable()
            if not ps_exe:
                raise RuntimeError("PowerShell executable ('pwsh' or 'powershell.exe') was not found on this system.")
            cmd = [
                ps_exe,
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy", "Bypass",
                "-File", target_script
            ] + args_list

        elif script_type_lower == "batch":
            if not IS_WINDOWS:
                # Check for wine or throw informative error
                wine = shutil.which("wine")
                if wine:
                    cmd = ["wine", "cmd.exe", "/c", target_script] + args_list
                else:
                    raise RuntimeError("Batch (.bat/.cmd) scripts require a Windows environment or container.")
            else:
                comspec = os.getenv("COMSPEC", r"C:\Windows\System32\cmd.exe")
                # Format cmd invocation
                cmd = [comspec, "/c", target_script] + args_list

        elif script_type_lower == "python":
            python_exe = settings.PYTHON_PATH or sys.executable
            cmd = [python_exe, "-u", target_script] + args_list

        elif script_type_lower == "shell":
            sh_exe = shutil.which("bash") or shutil.which("sh")
            if not sh_exe:
                if IS_WINDOWS:
                    raise RuntimeError("Bash/Shell interpreter not found on this Windows host. Use PowerShell or Batch.")
                else:
                    sh_exe = "/bin/sh"
            cmd = [sh_exe, target_script] + args_list

        else:
            raise ValueError(f"Unsupported script type: {script_type}")

        logger.info(f"Executing command: {' '.join(cmd)} (cwd={cwd})")

        # Launch process asynchronously
        start_time = time.monotonic()
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
            env=execution_env
        )

        try:
            # Wait for execution with timeout
            stdout_data, stderr_data = await asyncio.wait_for(
                process.communicate(),
                timeout=float(timeout_seconds)
            )
            result.exit_code = process.returncode
            result.stdout = stdout_data.decode("utf-8", errors="replace")
            result.stderr = stderr_data.decode("utf-8", errors="replace")

            if result.exit_code == 0:
                result.status = "success"
            else:
                result.status = "failed"
                result.error_message = f"Process exited with non-zero exit code {result.exit_code}"

        except asyncio.TimeoutError:
            result.status = "timeout"
            result.error_message = f"Job timed out after {timeout_seconds} seconds. Terminating process tree..."
            logger.warning(result.error_message)

            # Terminate process tree
            try:
                if IS_WINDOWS:
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                        capture_output=True,
                        check=False
                    )
                else:
                    process.kill()
            except Exception as kill_err:
                logger.error(f"Failed to kill process {process.pid}: {kill_err}")

            result.exit_code = -1

    except Exception as e:
        logger.error(f"Error during job execution: {e}", exc_info=True)
        result.status = "failed"
        result.error_message = str(e)
        result.exit_code = -1

    finally:
        result.finished_at = datetime.now(timezone.utc)
        if result.started_at:
            result.duration_seconds = round(
                (result.finished_at - result.started_at).total_seconds(), 3
            )
        # Clean up temporary inline script file
        if temp_script_path and temp_script_path.exists():
            try:
                temp_script_path.unlink()
            except Exception:
                pass

    return result
