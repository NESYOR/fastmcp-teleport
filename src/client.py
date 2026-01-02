import subprocess
import logging
from typing import List, Optional, Dict, Any

# Configure logging
logger = logging.getLogger("teleport_mcp")

class TshClient:
    def __init__(self, dry_run: bool = False, timeout: int = 30, max_output: int = 4000):
        self.dry_run = dry_run
        self.timeout = timeout
        self.max_output = max_output

    def run(self, args: List[str], env: Optional[Dict[str, str]] = None) -> str:
        """
        Executes a tsh command safely.
        
        Args:
            args: List of arguments starting with the subcommand (e.g. ["ls"]). 
                  The 'tsh' binary is prepended automatically.
            env: Optional environment variables.
            
        Returns:
            Combined stdout/stderr string.
        """
        full_command = ["tsh"] + args
        
        if self.dry_run:
            msg = f"[DRY RUN] Would execute: {' '.join(full_command)}"
            logger.info(msg)
            return msg

        try:
            logger.debug(f"Executing: {' '.join(full_command)}")
            result = subprocess.run(
                full_command,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                env=env,
                check=False # We handle return codes manually if needed
            )
            
            output = result.stdout + "\n" + result.stderr
            
            # Safety: Truncate output to prevent context window flooding
            if len(output) > self.max_output:
                output = output[:self.max_output] + f"\n... [Output truncated to {self.max_output} chars]"
                
            if result.returncode != 0:
                return f"Error (Exit Code {result.returncode}):\n{output}"
                
            return output.strip()

        except subprocess.TimeoutExpired:
            return f"Error: Command timed out after {self.timeout} seconds."
        except FileNotFoundError:
            return "Error: 'tsh' executable not found. Is Teleport installed and in your PATH?"
        except Exception as e:
            return f"Error executing tsh: {str(e)}"

# Singleton instance placeholder (initialized in main)
tsh = None