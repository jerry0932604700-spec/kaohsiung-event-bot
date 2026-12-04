
# -*- coding: utf-8 -*-
"""Supabase public read helper for Kaohsiung Event System."""

from __future__ import annotations

import os
from typing import Any

import requests


def _secret(name: str) -> str:
    """Read Streamlit Secrets first, then environment variables."""
    try:
        import streamlit as st
        value = st.secrets.get(name, "")
        if value:
            return str(value).strip()
    except Exception:
        pass

    return os.getenv(name, "").strip()


def supabase_configured() -> bool:
    return bool(_secret("SUPABASE_URL") and _secret("SUPABASE_KEY"))


def get_connection_status() -> tuple[bool, str]:
    if not supabase_configured():
        return False, "尚未設定 SUPABASE_URL 或 SUPABASE_KEY"

    try:
        events = fetch_events_from_supabase()
        return True, f"Supabase 連線成功，目前讀取 {len(events)} 筆活動"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {str(exc)[:250]}"


def _date_part(value: Any) -> str:
    if not value:
        return ""
    return str(value)[:10]


def fetch_events_from_supabase() -> list[dict]:
    """Read public events using the Supabase publishable/anon key."""
    url = _secret("SUPABASE_URL").rstrip("/")
    key = _secret("SUPABASE_KEY")

    if not url or not key:
        raise RuntimeError("未設定 SUPABASE_URL / SUPABASE_KEY")

    endpoint = f"{url}/rest/v1/events"

    params = {
        "select": "*",
        "order": "start_at.asc.nullslast",
        "limit": "1000",
    }

    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
    }

    response = requests.get(
        endpoint,
        params=params,
        headers=headers,
        timeout=20,
    )

    if response.status_code >= 400:
        raise RuntimeError(
            f"Supabase HTTP {response.status_code}: {response.text[:300]}"
        )

    payload = response.json()

    if not isinstance(payload, list):
        raise ValueError("Supabase events 回傳格式不是清單")

    output = []

    for row in payload:
        if not isinstance(row, dict):
            continue

        status = str(row.get("event_status") or "").lower()

        if status in {"ended", "cancelled"}:
            continue

        title = (
            row.get("title")
            or row.get("event_name")
            or row.get("name")
            or "未命名活動"
        )

        start = (
            row.get("start_at")
            or row.get("start_date")
            or row.get("date_text")
        )

        end = (
            row.get("end_at")
            or row.get("end_date")
            or start
        )

        category = (
            row.get("primary_category")
            or row.get("category")
            or "其他活動"
        )

        output.append({
            "id": row.get("id", ""),
            "name": str(title),
            "type": str(category),
            "start": _date_part(start),
            "end": _date_part(end),
            "place": str(
                row.get("venue_name")
                or row.get("place")
                or "詳見官方公告"
            ),
            "address": str(row.get("address") or ""),
            "price": str(
                row.get("price_text")
                or ("免費" if row.get("is_free") else "請以官方公告為準")
            ),
            "description": str(
                row.get("description")
                or "詳細內容請查看官方來源。"
            ),
            "url": str(
                row.get("official_url")
                or row.get("url")
                or ""
            ),
            "source": "Supabase 已保存資料",
            "confidence_status": str(
                row.get("confidence_status")
                or "needs_confirmation"
            ),
        })

    return output


# Compatibility alias for older modules.
def get_public_events() -> list[dict]:
    return fetch_events_from_supabase()
