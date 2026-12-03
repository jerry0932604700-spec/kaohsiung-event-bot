# -*- coding: utf-8 -*-
"""Supabase REST helper；網站端使用 Publishable/anon key 並遵守 RLS。"""
import os
import requests
import streamlit as st

def _secret(name):
    try:
        v = st.secrets.get(name, "")
        if v:
            return str(v).strip()
    except Exception:
        pass
    return os.getenv(name, "").strip()

def config():
    url, key = _secret("SUPABASE_URL").rstrip("/"), _secret("SUPABASE_KEY")
    if not url or not key:
        raise RuntimeError("尚未設定 SUPABASE_URL / SUPABASE_KEY，請設定 Streamlit Secrets。")
    return url, key

def _headers(key):
    return {"apikey": key, "Authorization": f"Bearer {key}", "Accept": "application/json"}

def get_public_events(limit=1000):
    url, key = config()
    r = requests.get(f"{url}/rest/v1/events", params={"select": "*", "limit": str(limit)}, headers=_headers(key), timeout=25)
    if not r.ok:
        raise RuntimeError(f"Supabase HTTP {r.status_code}: {r.text[:500]}")
    data = r.json()
    if not isinstance(data, list):
        raise RuntimeError("Supabase 回傳格式不是清單。")
    return data

def get_connection_status():
    url, key = config()
    r = requests.get(f"{url}/rest/v1/events", params={"select": "id", "limit": "1"}, headers=_headers(key), timeout=15)
    return {"connected": r.ok, "http_status": r.status_code, "message": "連線正常" if r.ok else r.text[:300]}
