"""Code-editor integration that does not need Qt: the VS Code bridge."""

from .vscode import find_vscode, open_in_vscode, vscode_command

__all__ = ["find_vscode", "open_in_vscode", "vscode_command"]
