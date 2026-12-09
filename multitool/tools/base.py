"""Interface every MultiTool tool implements."""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

from PySide6.QtWidgets import QWidget

if TYPE_CHECKING:
    from multitool.app import AppContext


@dataclass
class HotkeyAction:
    key: str            # settings key under "hotkeys", e.g. "campaign_toggle"
    label: str          # shown in settings
    callback: Callable[[], None]


class Tool:
    id: str = ""
    name: str = ""
    description: str = ""

    def __init__(self, ctx: "AppContext"):
        self.ctx = ctx
        self.settings = ctx.settings

    def hotkey_actions(self) -> list[HotkeyAction]:
        return []

    def on_hotkeys_registered(self) -> None:
        """Called after all hotkeys were re-registered (tools with dynamic hotkeys re-add them)."""

    def page(self) -> QWidget:
        """Widget shown in the main window when this tool is selected."""
        raise NotImplementedError

    def header_widget(self) -> QWidget | None:
        """Optional widget shown in the main window's header bar, visible whatever page is selected."""
        return None

    def settings_widget(self) -> QWidget | None:
        """Optional tool-specific section for the Settings page."""
        return None

    def on_game_changed(self, game: str) -> None:
        pass

    def shutdown(self) -> None:
        pass

    # ----- helpers for tools -----
    def open_page(self) -> None:
        """Bring the main window up on this tool's page."""
        self.ctx.window.nav.setCurrentRow(self.ctx.tools.index(self))
        self.ctx.show_window()
