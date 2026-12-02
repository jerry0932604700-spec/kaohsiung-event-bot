











# -*- coding: utf-8 -*-
"""Supabase REST read helper. Uses Publishable/anon key for public read only."""
from __future__ import annotations
import os
from datetime import datetime
from typing import Any
import requests

def _secret(name: str) -> str:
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

def _date_part(value: Any) -> str:
    if not value:
        return ""
    text = str(value)
    return text[:10] if len(text) >= 10 else text

def fetch_events_from_supabase() -> list[dict]:
    """Read public events; does not write and never requires service_role on website."""
    url = _secret("SUPABASE_URL").rstrip("/")
    key = _secret("SUPABASE_KEY")
    if not url or not key:
        raise RuntimeError("未設定 SUPABASE_URL / SUPABASE_KEY")
    endpoint = url + "/rest/v1/events"
    params = {
        "select": "id,title,description,primary_category,secondary_tags,start_at,end_at,date_text,venue_name,address,price_text,is_free,official_url,event_status,confidence_status,last_updated_at",
        "order": "start_at.asc.nullslast",
        "limit": "1000",
    }
    headers = {"apikey": key, "Authorization": f"Bearer {key}", "Accept": "application/json"}
    response = requests.get(endpoint, params=params, headers=headers, timeout=20)
    if response.status_code >= 400:
        detail = response.text[:300]
        raise RuntimeError(f"Supabase HTTP {response.status_code}: {detail}")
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
        output.append({
            "id": row.get("id", ""),
            "name": str(row.get("title") or "未命名活動"),
            "type": str(row.get("primary_category") or "其他活動"),
            "start": _date_part(row.get("start_at")) or _date_part(row.get("date_text")),
            "end": _date_part(row.get("end_at")) or _date_part(row.get("start_at")),
            "place": str(row.get("venue_name") or "詳見官方公告"),
            "address": str(row.get("address") or ""),
            "price": str(row.get("price_text") or ("免費" if row.get("is_free") else "請以主辦單位公告為準")),
            "description": str(row.get("description") or "詳細內容請查看官方來源。"),
            "url": str(row.get("official_url") or ""),
            "source": "Supabase 已保存資料",
            "confidence_status": str(row.get("confidence_status") or "needs_confirmation"),
        })
    return output


⋮⋮⋮⋮⋮⋮⋮⋮