"""JSON-schema tool definitions exposed to chat models.

Names match :class:`dir_ai.execution.ToolExecutor` methods so a model tool call
maps directly onto ``executor.call(name, **arguments)``.
"""

from __future__ import annotations

from typing import Any

TOOL_SCHEMAS: tuple[dict[str, Any], ...] = (
    {
        "name": "list_directory",
        "description": (
            "List files and folders inside the workspace. Set recursive=true for a full tree. "
            "Paths are relative to the workspace root."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Directory path relative to the workspace root.",
                    "default": ".",
                },
                "recursive": {
                    "type": "boolean",
                    "description": "Walk subdirectories when true.",
                    "default": False,
                },
                "max_entries": {
                    "type": "integer",
                    "description": "Maximum number of entries to return.",
                    "default": 500,
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "read_file",
        "description": (
            "Read a UTF-8 text file from the workspace, paged by line. "
            "Returns line-numbered content and the total line count."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "filename": {
                    "type": "string",
                    "description": "Path relative to the workspace root.",
                },
                "offset": {
                    "type": "integer",
                    "description": "Zero-based line number to start at.",
                    "default": 0,
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum lines to return.",
                    "default": 200,
                },
            },
            "required": ["filename"],
            "additionalProperties": False,
        },
    },
    {
        "name": "grep",
        "description": (
            "Search workspace file contents with a regular expression. "
            "Returns matching file paths and lines."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "Regular expression to search for.",
                },
                "path": {
                    "type": "string",
                    "description": "File or directory to search, relative to the workspace root.",
                    "default": ".",
                },
                "max_results": {
                    "type": "integer",
                    "description": "Maximum matching lines to return.",
                    "default": 100,
                },
                "case_sensitive": {
                    "type": "boolean",
                    "description": "Match case-sensitively when true.",
                    "default": True,
                },
            },
            "required": ["pattern"],
            "additionalProperties": False,
        },
    },
    {
        "name": "glob",
        "description": "Find workspace paths matching a glob pattern such as '**/*.py'.",
        "parameters": {
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "Glob pattern, for example 'src/**/*.ts'.",
                },
                "path": {
                    "type": "string",
                    "description": "Directory to search, relative to the workspace root.",
                    "default": ".",
                },
                "max_results": {
                    "type": "integer",
                    "description": "Maximum paths to return.",
                    "default": 200,
                },
            },
            "required": ["pattern"],
            "additionalProperties": False,
        },
    },
    {
        "name": "write_file",
        "description": (
            "Create or overwrite a file with exact content. "
            "Requires user approval unless the policy denies writes."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "filename": {
                    "type": "string",
                    "description": "Path relative to the workspace root.",
                },
                "content": {
                    "type": "string",
                    "description": "Exact complete file content to write.",
                },
            },
            "required": ["filename", "content"],
            "additionalProperties": False,
        },
    },
    {
        "name": "edit_file",
        "description": (
            "Replace exactly one occurrence of old text with new text in an existing file. "
            "Fails when old is missing or appears more than once. Requires user approval."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "filename": {
                    "type": "string",
                    "description": "Path relative to the workspace root.",
                },
                "old": {
                    "type": "string",
                    "description": "Exact existing text to replace; must be unique in the file.",
                },
                "new": {
                    "type": "string",
                    "description": "Replacement text.",
                },
            },
            "required": ["filename", "old", "new"],
            "additionalProperties": False,
        },
    },
    {
        "name": "run_command",
        "description": (
            "Run a local command without a shell. Requires user approval. "
            "argv[0] is the executable and the working directory is inside the workspace."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "argv": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "description": "Argument vector, for example ['python', '-m', 'pytest'].",
                },
                "cwd": {
                    "type": "string",
                    "description": "Working directory relative to the workspace root.",
                    "default": ".",
                },
                "timeout": {
                    "type": "number",
                    "description": "Timeout in seconds.",
                    "default": 30.0,
                },
                "reason": {
                    "type": "string",
                    "description": "Short explanation shown to the user in the approval prompt.",
                    "default": "",
                },
            },
            "required": ["argv"],
            "additionalProperties": False,
        },
    },
)

__all__ = ["TOOL_SCHEMAS"]
