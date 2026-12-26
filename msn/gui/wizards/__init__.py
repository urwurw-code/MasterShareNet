"""Пошаговые мастера приложения."""

from msn.gui.wizards.account import LocalAccountDialog
from msn.gui.wizards.connect import ConnectWizard
from msn.gui.wizards.setup import SetupWizard
from msn.gui.wizards.share import ShareWizard

__all__ = ["SetupWizard", "ShareWizard", "ConnectWizard", "LocalAccountDialog"]
