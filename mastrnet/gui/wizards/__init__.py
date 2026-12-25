"""Пошаговые мастера приложения."""

from mastrnet.gui.wizards.account import LocalAccountDialog
from mastrnet.gui.wizards.connect import ConnectWizard
from mastrnet.gui.wizards.setup import SetupWizard
from mastrnet.gui.wizards.share import ShareWizard

__all__ = ["SetupWizard", "ShareWizard", "ConnectWizard", "LocalAccountDialog"]
