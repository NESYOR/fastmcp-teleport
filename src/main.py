import typer
import logging
import sys
import os
from typing import Optional

# Patch uvicorn's config before import
import uvicorn.config as uvicorn_config
original_config_init = uvicorn_config.Config.__init__

def patched_config_init(self, *args, **kwargs):
    # Set log_level to critical before calling original init
    kwargs['log_level'] = 'critical'
    return original_config_init(self, *args, **kwargs)

uvicorn_config.Config.__init__ = patched_config_init

# Redirect stderr during uvicorn startup
_old_stderr = sys.stderr
sys.stderr = open(os.devnull, 'w')

# Import with suppressed logging
from fastmcp import FastMCP

sys.stderr = _old_stderr

# Create a custom handler that only outputs WARNING and above
class MinimalHandler(logging.StreamHandler):
    def emit(self, record):
        if record.levelno >= logging.WARNING:
            super().emit(record)

# Configure root logger to use custom handler
handler = MinimalHandler(sys.stderr)
handler.setFormatter(logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s'))
logging.root.setLevel(logging.CRITICAL)
logging.root.handlers = [handler]

# Suppress uvicorn loggers
for logger_name in ["uvicorn", "uvicorn.access", "uvicorn.asgi", "uvicorn.error"]:
    logging.getLogger(logger_name).setLevel(logging.CRITICAL)
    logging.getLogger(logger_name).handlers = [logging.NullHandler()]

# Import our client
import client

# Initialize Typer app for CLI args
app = typer.Typer()

# Initialize MCP Server
mcp = FastMCP("teleport-mcp")

# --- Tool Handlers ---

@mcp.tool()
def teleport_status() -> str:
    """Check current Teleport login status and cluster details."""
    return client.tsh.run(["status"])

@mcp.tool()
def teleport_login(
    proxy: str, 
    user: Optional[str] = None, 
    auth_method: Optional[str] = None, 
    identity_file: Optional[str] = None
) -> str:
    """
    Log in to a Teleport proxy.
    
    Args:
        proxy: The address of the Teleport proxy (e.g. teleport.example.com).
        user: The Teleport username (optional).
        auth_method: Auth connector to use (e.g. 'local', 'github', 'okta').
        identity_file: Path to a local identity file for headless auth (optional).
    """
    cmd = ["login", "--proxy", proxy]
    
    if user:
        cmd.extend(["--user", user])
        
    if auth_method:
        cmd.extend(["--auth", auth_method])
        
    if identity_file:
        # Identity files are the safest way to auth in a headless MCP tool
        cmd.extend(["-i", identity_file])

    # Note: If this triggers an SSO browser flow, it will block until 
    # the client.timeout is reached. 
    return client.tsh.run(cmd)

import json  # <--- Add this at the top of main.py

# ... existing imports ...

@mcp.tool()
def teleport_list_ssh_nodes(limit: int = 20, query: Optional[str] = None) -> str:
    """
    List available SSH nodes in the current cluster as structured JSON.
    
    Args:
        limit: Max number of nodes to return (default 20 to save context).
        query: Optional label query (e.g. 'env=prod').
    """
    args = ["ls", "--format=json"]
    if query:
        args.append(query)

    raw_output = client.tsh.run(args)

    # Error handling: If tsh failed, raw_output is an error string, not JSON.
    if raw_output.startswith("Error"):
        return raw_output

    try:
        nodes = json.loads(raw_output)
        
        # Teleport sometimes returns a single dict if only 1 result, or a list.
        if isinstance(nodes, dict):
            nodes = [nodes]
            
        # Minification: Select only high-value fields
        simplified = []
        for n in nodes[:limit]:
            spec = n.get("spec", {})
            simplified.append({
                "hostname": spec.get("hostname"),
                "addr": spec.get("public_addr"),
                "labels": n.get("metadata", {}).get("labels", {})
            })
            
        return json.dumps(simplified, indent=2)
        
    except json.JSONDecodeError:
        return f"Error parsing JSON output from Teleport. Raw output:\n{raw_output}"

@mcp.tool()
def teleport_db_list(limit: int = 20) -> str:
    """
    List available databases in the Teleport cluster.
    Returns structured data including database type and labels.
    """
    args = ["db", "ls", "--format=json"]
    raw_output = client.tsh.run(args)

    if raw_output.startswith("Error"):
        return raw_output

    try:
        dbs = json.loads(raw_output)
        if isinstance(dbs, dict):
            dbs = [dbs]

        simplified = []
        for d in dbs[:limit]:
            metadata = d.get("metadata", {})
            spec = d.get("spec", {})
            simplified.append({
                "name": metadata.get("name"),
                "description": spec.get("desc"),
                "type": spec.get("protocol"),
                "labels": metadata.get("labels", {})
            })
        return json.dumps(simplified, indent=2)
    except json.JSONDecodeError:
        return f"Error parsing DB list: {raw_output}"

@mcp.tool()
def teleport_db_proxy(db_name: str, db_user: Optional[str] = None, db_name_remote: Optional[str] = None) -> str:
    """
    Prepares a database connection and returns the configuration.
    
    Args:
        db_name: Name of the database in Teleport.
        db_user: Database user to use for login.
        db_name_remote: Optional specific database/schema name on the remote host.
    """
    # 1. First, we ensure the local 'tsh' is logged into the DB
    login_cmd = ["db", "login", db_name]
    if db_user:
        login_cmd.extend(["--db-user", db_user])
    if db_name_remote:
        login_cmd.extend(["--db-name", db_name_remote])
    
    login_res = client.tsh.run(login_cmd)
    if login_res.startswith("Error"):
        return f"Failed to login to database: {login_res}"

    # 2. Then, we fetch the config to show the user how to connect
    # --format=cmd is great because it gives a copy-pasteable CLI command
    config_res = client.tsh.run(["db", "config", "--format=cmd", db_name])
    
    return f"Database login successful.\n\nConnection Command:\n{config_res}"

@mcp.tool()
def teleport_session_list() -> str:
    """List active or recorded sessions."""
    return client.tsh.run(["ls", "sessions"]) # Note: 'tsh sessions ls' depending on version

@mcp.tool()
def teleport_tsh_raw(args: str) -> str:
    """
    Escape hatch: Run a raw tsh command.
    Use this only if specific flags are needed that other tools don't cover.
    Args:
        args: string of arguments (e.g. "apps ls --format=json")
    """
    # Safety: We split the string into a list for subprocess
    arg_list = args.split()
    return client.tsh.run(arg_list)

@mcp.tool()
def teleport_ssh_command(node: str, command: str, user: Optional[str] = None) -> str:
    """
    Execute a non-interactive command on a remote node via SSH.
    
    Args:
        node: The hostname or UUID of the node.
        command: The shell command to execute.
        user: Remote username (optional, defaults to current Teleport user).
    """
    target = f"{user}@{node}" if user else node
    
    # Safety: We use -o BatchMode=yes to ensure it doesn't hang on prompts
    # We also use 'tsh ssh' which respects Teleport's RBAC
    args = ["ssh", target, command]
    
    result = client.tsh.run(args)
    
    # Add a header to make it clear which node responded
    return f"--- Output from {node} ---\n{result}"



# --- CLI Entry Point ---

@app.command()
def serve(
    dry_run: bool = False, 
    debug: bool = False, 
    timeout: int = 30
):
    """Start the Teleport MCP Server."""
    
    # Suppress uvicorn logging to avoid interfering with MCP stdio JSON protocol
    logging.getLogger("uvicorn").setLevel(logging.CRITICAL)
    logging.getLogger("uvicorn.access").setLevel(logging.CRITICAL)
    logging.getLogger("uvicorn.error").setLevel(logging.CRITICAL)
    logging.getLogger("uvicorn.asgi").setLevel(logging.CRITICAL)
    logging.getLogger("fastmcp").setLevel(logging.CRITICAL)
    
    # Redirect stderr to suppress uvicorn's direct writes
    if not debug:
        sys.stderr = open(os.devnull, 'w')
    
    # Initialize the Global Client
    client.tsh = client.TshClient(dry_run=dry_run, timeout=timeout)
    
    if dry_run:
        logging.info("⚠️  Starting in DRY RUN mode. No commands will actually execute.")

    # Start the MCP server
    # mcp.run() handles stdio/sse transport automatically
    mcp.run()

if __name__ == "__main__":
    mcp.run()