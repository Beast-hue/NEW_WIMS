"""Shared UI presentation helpers for badges, formatting, and feedback."""

from __future__ import annotations

import streamlit as st


ROLE_DISPLAY = {
    "manager": ("Manager", "blue", ":material/admin_panel_settings:"),
    "employee": ("Employee", "green", ":material/badge:"),
    "storekeeper": ("Storekeeper", "orange", ":material/warehouse:"),
}

STOCK_STATUS_DISPLAY = {
    "LOW": ("LOW", "red", ":material/error:"),
    "MEDIUM": ("MEDIUM", "orange", ":material/warning:"),
    "HIGH": ("HIGH", "green", ":material/check_circle:"),
}

ORDER_STATUS_DISPLAY = {
    "Pending": ("Pending", "orange", ":material/schedule:"),
    "Processing": ("Processing", "blue", ":material/sync:"),
    "Completed": ("Completed", "green", ":material/check_circle:"),
    "Cancelled": ("Cancelled", "red", ":material/cancel:"),
}


def render_role_badge(role: str) -> None:
    """Render a native Streamlit color badge for the user's role."""
    label, color, icon = ROLE_DISPLAY.get(role, (role.title(), "gray", ":material/person:"))
    st.badge(label, icon=icon, color=color)


def render_stock_badge(status: str) -> None:
    """Render a native Streamlit color badge for LOW/MEDIUM/HIGH stock."""
    label, color, icon = STOCK_STATUS_DISPLAY.get(status, (status, "gray", ":material/help:"))
    st.badge(label, icon=icon, color=color)


def format_stock_indicator(status: str) -> str:
    """Return clear text indicator for dataframe cells."""
    if status == "LOW":
        return "🔴 LOW"
    if status == "MEDIUM":
        return "🟠 MEDIUM"
    if status == "HIGH":
        return "🟢 HIGH"
    return status


def format_order_indicator(status: str) -> str:
    """Return clear text indicator for order status cells."""
    mapping = {
        "Pending": "🟠 Pending",
        "Processing": "🔵 Processing",
        "Completed": "🟢 Completed",
        "Cancelled": "🔴 Cancelled",
    }
    return mapping.get(status, status)
