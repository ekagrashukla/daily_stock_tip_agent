import base64
import os
import streamlit as st
import requests
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor
import smtplib
import ssl
import re
import time
import uuid
import binascii
import hashlib
import hmac
import secrets
import json
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from urllib.parse import quote
import dns.resolver
from pymongo import MongoClient
from pymongo.errors import ConfigurationError, DuplicateKeyError, PyMongoError
from streamlit_js_eval import streamlit_js_eval
from pydantic import BaseModel, Field, ValidationInfo, field_validator
from xml.etree import ElementTree
from pydantic_ai import Agent
from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.providers.google import GoogleProvider
from pydantic_ai.providers.openai import OpenAIProvider
from dotenv import load_dotenv

import auth_sessions
import recommendation_quota
import user_profiles

# Load variables from .env file
load_dotenv()


def get_secret(name: str) -> str:
    value = os.getenv(name, "").strip()
    if value:
        return value
    try:
        return str(st.secrets.get(name, "")).strip()
    except (FileNotFoundError, KeyError):
        return ""


def get_mongodb_uri() -> str:
    uri = get_secret("MONGODB_URI")
    password = get_secret("MONGODB_PASSWORD")
    if uri:
        if "<db_password>" in uri:
            if not password:
                raise RuntimeError("MONGODB_PASSWORD is not configured")
            uri = uri.replace("<db_password>", quote(password, safe=""))
        return uri
    if password:
        return (
            "mongodb+srv://ekagra:"
            f"{quote(password, safe='')}"
            "@helloworld.14g3m.mongodb.net/qosh"
        )
    raise RuntimeError("MONGODB_URI or MONGODB_PASSWORD is not configured")


@st.cache_resource(ttl=3600, show_spinner=False)
def get_mongodb_client(uri: str) -> MongoClient:
    try:
        client = MongoClient(uri, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000)
    except ConfigurationError as error:
        if not isinstance(error.__cause__, dns.resolver.LifetimeTimeout):
            raise
        dns.resolver.reset_default_resolver()
        client = MongoClient(uri, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000)
    client.admin.command("ping")
    return client


def get_qosh_database():
    database_name = get_secret("MONGODB_DB") or "qosh"
    return get_mongodb_client(get_mongodb_uri())[database_name]


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        600_000,
    )
    return (
        "$pbkdf2_sha256$600000$"
        f"{base64.urlsafe_b64encode(salt).decode('ascii').rstrip('=')}$"
        f"{base64.urlsafe_b64encode(digest).decode('ascii').rstrip('=')}"
    )


def verify_password(password: str, encoded_hash: str) -> bool:
    try:
        algorithm, iterations, salt_text, digest_text = encoded_hash.split("$")[1:]
        if algorithm != "pbkdf2_sha256":
            return False
        salt = base64.urlsafe_b64decode(salt_text + "=" * (-len(salt_text) % 4))
        expected = base64.urlsafe_b64decode(digest_text + "=" * (-len(digest_text) % 4))
        actual = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt,
            int(iterations),
        )
        return hmac.compare_digest(actual, expected)
    except (binascii.Error, ValueError, TypeError):
        return False


def register_user(database, name: str, email: str, password: str) -> tuple[dict | None, str | None]:
    name = name.strip()
    email = email.strip().casefold()
    if not name:
        return None, "Enter your name."
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return None, "Enter a valid email address."
    if len(password) < 8:
        return None, "Password must be at least 8 characters."

    users = database["users"]
    users.create_index("email", unique=True)
    now = datetime.now(timezone.utc)
    try:
        result = users.insert_one(
            {
                "name": name,
                "email": email,
                "password_hash": hash_password(password),
                "created_at": now,
            }
        )
    except DuplicateKeyError:
        return None, "An account with this email already exists."
    except PyMongoError as error:
        return None, f"Could not create account: {error}"

    return user_profiles.public_user({"_id": result.inserted_id, "name": name, "email": email}), None


def authenticate_user(database, email: str, password: str) -> tuple[dict | None, str | None]:
    email = email.strip().casefold()
    user = database["users"].find_one({"email": email})
    if user is None or not verify_password(password, user.get("password_hash", "")):
        return None, "Invalid email or password."
    return user_profiles.public_user(user), None


def restore_auth_from_browser():
    if "auth_user" in st.session_state and "auth_session_hash" in st.session_state:
        return
    st.session_state.pop("auth_user", None)
    if st.session_state.get("auth_logged_out"):
        return
    token = streamlit_js_eval(
        js_expressions="window.parent.sessionStorage.getItem('qosh_auth_token')",
        key="restore_auth_user",
    )
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return
    session_hash = auth_sessions.token_hash(token)
    try:
        user = auth_sessions.load_user(get_qosh_database(), session_hash)
    except (PyMongoError, RuntimeError) as error:
        st.error(f"Could not restore login: {error}")
        return
    if user:
        st.session_state["auth_user"] = user
        st.session_state["auth_session_hash"] = session_hash


def store_auth_in_browser(token: str):
    st.html(
        f"""
        <script>
        window.parent.sessionStorage.setItem(
            'qosh_auth_token',
            {json.dumps(token)}
        );
        window.parent.sessionStorage.removeItem('qosh_auth_user');
        </script>
        """,
        unsafe_allow_javascript=True,
    )
    time.sleep(0.1)


def clear_auth_from_browser():
    st.html(
        """
        <script>
        window.parent.sessionStorage.removeItem('qosh_auth_user');
        window.parent.sessionStorage.removeItem('qosh_auth_token');
        </script>
        """,
        unsafe_allow_javascript=True,
    )
    time.sleep(0.1)


def start_user_session(user: dict):
    token = auth_sessions.create(get_qosh_database(), user)
    st.session_state.pop("recommendation", None)
    st.session_state.pop("recommendation_market", None)
    st.session_state.pop("recommendation_delivery_notice", None)
    st.session_state["auth_user"] = user
    st.session_state["auth_session_hash"] = auth_sessions.token_hash(token)
    st.session_state.pop("auth_logged_out", None)
    st.session_state.pop("profile_login_required", None)
    st.session_state.pop("profile_save_notice", None)
    st.session_state["active_dialog"] = None
    st.session_state.pop("recommendation_login_required", None)
    store_auth_in_browser(token)


def get_online_user_count() -> tuple[int | None, str | None]:
    try:
        database = get_qosh_database()
        session_id = st.session_state.setdefault("presence_id", str(uuid.uuid4()))
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(seconds=60)
        presence = database["online_presence"]
        presence.update_one(
            {"session_id": session_id},
            {"$set": {"last_seen": now}},
            upsert=True,
        )
        presence.delete_many({"last_seen": {"$lt": cutoff}})
        return presence.count_documents({"last_seen": {"$gte": cutoff}}), None
    except (PyMongoError, RuntimeError) as error:
        return None, f"MongoDB presence unavailable: {error}"


market_background = base64.b64encode(
    (Path(__file__).resolve().parent / "assets" / "new_bg.png").read_bytes()
).decode("ascii")

# Page Configuration
st.set_page_config(page_title="Qosh", page_icon="📻", layout="wide")
st.markdown(
    """
    <style>
    :root {
        --market-ink: #202b2a;
        --market-paper: #f4f6f2;
        --market-green: #2d7158;
        --market-gold: #c99a35;
        --market-red: #bd4941;
        --market-blue: #456873;
        --market-line: #d8e0db;
    }
    .stApp {
        min-height: 100vh;
        color: #fff;
        background-color: #111;
        background-image:
            linear-gradient(90deg, rgba(9, 15, 17, 0.65) 0%, rgba(9, 15, 17, 0.24) 58%, rgba(9, 15, 17, 0.12) 100%),
            linear-gradient(0deg, rgba(9, 15, 17, 0.78) 0%, rgba(9, 15, 17, 0.08) 68%),
            url("data:image/png;base64,__MARKET_BACKGROUND__");
        background-size: cover;
        background-position: center center;
        background-repeat: no-repeat;
        background-attachment: fixed;
    }
    [data-testid="stHeader"] { background: transparent; }
    [data-testid="stAppDeployButton"],
    [data-testid="stToolbarActions"] {
        display: none !important;
    }
    .block-container { width: 100%; max-width: none; padding: 0 !important; margin: 0 !important; }
    [data-testid="stSidebar"] {
        display: none !important;
    }
    [data-testid="stSidebar"] * { color: var(--market-ink); }
    h1, h2, h3 {
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif !important;
        font-weight: 650;
        letter-spacing: -0.02em;
    }
    h1 { color: var(--market-ink) !important; }
    .st-key-market_hero {
        position: relative;
        min-height: 100vh;
        box-sizing: border-box;
        padding: 0;
        color: #fff;
    }
    .qosh-wordmark {
        position: absolute;
        top: 31%;
        left: 50%;
        z-index: 1;
        margin: 0;
        color: #fff8dc;
        font-family: "Arial Black", "Helvetica Neue", Arial, sans-serif;
        font-size: clamp(3.2rem, 13vw, 12rem);
        font-weight: 900;
        font-style: normal;
        line-height: 0.9;
        letter-spacing: -0.065em;
        transform: translateX(-50%);
        white-space: nowrap;
        text-shadow:
            0 3px 0 rgba(79, 48, 29, 0.58),
            0 8px 24px rgba(0, 0, 0, 0.42);
        pointer-events: none;
    }
    .qosh-tagline {
        position: absolute;
        top: calc(31% + clamp(5.2rem, 13vw, 13rem));
        left: 50%;
        z-index: 2;
        transform: translateX(-50%);
        margin: 0;
        color: rgba(255, 248, 220, 0.92);
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        font-size: clamp(0.85rem, 1.5vw, 1.25rem);
        font-weight: 600;
        letter-spacing: 0.08em;
        white-space: nowrap;
        text-shadow: 0 2px 12px rgba(0, 0, 0, 0.55);
        pointer-events: none;
    }
    .qosh-tagline::after {
        content: "";
        position: absolute;
        inset: -8px -16px;
        z-index: -1;
        background: rgba(9, 15, 17, 0.22);
        border-radius: 999px;
        filter: blur(8px);
    }
    .st-key-market_hero [data-testid="stElementContainer"]:has(.qosh-wordmark) {
        position: static;
    }
    .st-key-market_hero [data-testid="stElementContainer"]:has(.qosh-tagline) {
        position: static;
    }
    .st-key-market_hero [data-testid="stElementContainer"]:has(.qosh-scroll-cue) {
        position: static;
    }
    .qosh-scroll-cue {
        position: absolute;
        bottom: 56px;
        left: 50%;
        z-index: 3;
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 4px;
        color: rgba(255, 255, 255, 0.6);
        transform: translateX(-50%);
        opacity: 0.55;
        pointer-events: none;
        animation: qosh-scroll-bob 2.2s ease-in-out infinite;
    }
    .qosh-scroll-cue span {
        font-size: 10px;
        font-weight: 600;
        letter-spacing: 0.25em;
        line-height: 1;
        text-transform: uppercase;
    }
    .qosh-scroll-cue svg {
        width: 16px;
        height: 16px;
    }
    @keyframes qosh-scroll-bob {
        0%, 100% {
            transform: translateX(-50%) translateY(0);
            opacity: 0.55;
        }
        50% {
            transform: translateX(-50%) translateY(6px);
            opacity: 1;
        }
    }
    @media (prefers-reduced-motion: no-preference) {
        [data-testid="stMain"] {
            scroll-behavior: smooth;
        }
    }
    .st-key-about_section {
        width: 100%;
        min-height: 100vh;
        padding: 96px 8vw 110px;
        box-sizing: border-box;
        background: #1c0704;
        border-top: 1px solid rgba(245, 158, 11, 0.1);
        color: #fff;
    }
    #qosh-about {
        max-width: 1180px;
        margin: 0 auto;
        scroll-margin-top: 72px;
    }
    .qosh-about-intro {
        max-width: 860px;
        margin-bottom: 56px;
    }
    .qosh-about-kicker {
        margin: 0 0 12px;
        color: #fbbf24;
        font-size: 0.78rem;
        font-weight: 600;
        letter-spacing: 0.3em;
        text-transform: uppercase;
    }
    #qosh-about h2 {
        margin: 0 0 22px;
        color: #fff;
        font-size: clamp(2.2rem, 5vw, 4.6rem);
        line-height: 1.02;
        letter-spacing: -0.045em;
    }
    .qosh-about-copy {
        max-width: 760px;
        margin: 0;
        color: rgba(255, 255, 255, 0.7);
        font-size: clamp(1.05rem, 1.6vw, 1.28rem);
        line-height: 1.75;
    }
    .qosh-about-grid {
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 18px;
    }
    .qosh-about-card {
        min-height: 225px;
        padding: 24px;
        border: 1px solid rgba(255, 255, 255, 0.1);
        border-radius: 16px;
        background: rgba(255, 255, 255, 0.05);
    }
    .qosh-about-icon {
        display: flex;
        align-items: center;
        justify-content: center;
        width: 40px;
        height: 40px;
        margin-bottom: 16px;
        border: 1px solid rgba(245, 158, 11, 0.3);
        border-radius: 999px;
        background: rgba(245, 158, 11, 0.15);
        color: #fbbf24;
        font-size: 1.15rem;
        line-height: 1;
    }
    .qosh-about-card h3 {
        margin: 0 0 8px;
        color: #fff;
        font-size: 1.22rem;
        line-height: 1.25;
    }
    .qosh-about-card p {
        margin: 0;
        color: rgba(255, 255, 255, 0.6);
        font-size: 0.875rem;
        line-height: 1.65;
    }
    .st-key-faq_section {
        width: 100%;
        min-height: 100vh;
        padding: 96px 32px 110px;
        box-sizing: border-box;
        background: #120806;
        border-top: 1px solid rgba(255, 255, 255, 0.05);
        color: #fff;
    }
    #qosh-faq {
        max-width: 672px;
        margin: 0 auto;
        scroll-margin-top: 72px;
    }
    .qosh-faq-kicker {
        margin: 0 0 12px;
        color: #fbbf24;
        font-size: 0.75rem;
        font-weight: 600;
        letter-spacing: 0.3em;
        text-align: center;
        text-transform: uppercase;
    }
    #qosh-faq h2 {
        margin: 0 0 40px;
        color: #fff;
        font-family: Georgia, "Times New Roman", serif;
        font-size: clamp(2rem, 4vw, 2.25rem);
        font-weight: 400;
        line-height: 1.1;
        text-align: center;
    }
    .qosh-faq-list {
        display: grid;
        gap: 12px;
    }
    .qosh-faq-item {
        padding: 20px;
        border: 1px solid rgba(255, 255, 255, 0.1);
        border-radius: 12px;
        background: rgba(255, 255, 255, 0.05);
    }
    .qosh-faq-item summary {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 20px;
        color: #fff;
        font-size: 1rem;
        font-weight: 500;
        line-height: 1.5;
        cursor: pointer;
        list-style: none;
    }
    .qosh-faq-item summary::-webkit-details-marker {
        display: none;
    }
    .qosh-faq-chevron {
        flex: 0 0 auto;
        color: #fbbf24;
        font-size: 1.1rem;
        line-height: 1;
        transition: transform 180ms ease;
    }
    .qosh-faq-item[open] .qosh-faq-chevron {
        transform: rotate(180deg);
    }
    .qosh-faq-item p {
        margin: 12px 0 0;
        color: rgba(255, 255, 255, 0.6);
        font-size: 0.875rem;
        line-height: 1.625;
    }
    @media (min-width: 1000px) {
        .qosh-tagline {
            top: calc(31% + 11rem);
        }
    }
    .st-key-hero_actions,
    .st-key-hero_actions_second {
        position: absolute;
        top: 62%;
        left: 50%;
        width: 100vw !important;
        min-width: 100vw !important;
        max-width: 100vw !important;
        transform: translateX(-50%);
        z-index: 2;
        display: flex;
        flex-direction: row;
        justify-content: center;
        flex-wrap: wrap;
        gap: 1rem;
    }
    .st-key-hero_actions_second {
        top: 72%;
    }
    .st-key-hero_actions div[data-testid="stButton"],
    .st-key-hero_actions_second div[data-testid="stButton"] {
        position: relative;
        top: auto;
        left: auto;
        width: max-content;
        transform: none;
    }
    .st-key-hero_actions div[data-testid="stButton"] > button,
    .st-key-hero_actions_second div[data-testid="stButton"] > button {
        width: auto;
        min-height: 3.2rem;
        padding: 0.25rem 1.8rem;
        background: rgba(248, 248, 242, 0.22);
        backdrop-filter: blur(14px) saturate(140%);
        -webkit-backdrop-filter: blur(14px) saturate(140%);
        border: 1px solid rgba(255, 255, 255, 0.78);
        border-radius: 999px;
        color: #fff;
        font-weight: 800;
        text-shadow: 0 1px 2px rgba(0, 0, 0, 0.65);
        box-shadow: 0 8px 26px rgba(0, 0, 0, 0.28), inset 0 1px 0 rgba(255, 255, 255, 0.55);
        transition:
            transform 220ms cubic-bezier(0.22, 1, 0.36, 1),
            background-color 220ms ease,
            border-color 220ms ease,
            box-shadow 220ms ease;
    }
    .st-key-hero_actions div[data-testid="stButton"] > button:hover,
    .st-key-hero_actions_second div[data-testid="stButton"] > button:hover {
        background: rgba(255, 255, 255, 0.38);
        border-color: #fff;
        color: #fff;
        transform: translateY(-1px);
    }
    .st-key-hero_actions div[data-testid="stButton"] > button:active,
    .st-key-hero_actions_second div[data-testid="stButton"] > button:active {
        transform: translateY(0) scale(0.96);
        box-shadow: 0 4px 14px rgba(0, 0, 0, 0.24), inset 0 1px 0 rgba(255, 255, 255, 0.45);
    }
    .st-key-hero_actions button:disabled,
    .st-key-hero_actions_second button:disabled {
        opacity: 1;
        filter: none;
        cursor: not-allowed;
        min-height: 3.2rem;
        color: rgba(255, 255, 255, 0.92) !important;
        background: rgba(248, 248, 242, 0.22) !important;
        border: 1px solid rgba(255, 255, 255, 0.78) !important;
        border-radius: 999px !important;
        padding: 0.25rem 1.8rem !important;
        font-weight: 800 !important;
        text-shadow: 0 1px 2px rgba(0, 0, 0, 0.65);
        box-shadow:
            0 8px 26px rgba(0, 0, 0, 0.28),
            inset 0 1px 0 rgba(255, 255, 255, 0.55) !important;
        backdrop-filter: blur(14px) saturate(140%);
        -webkit-backdrop-filter: blur(14px) saturate(140%);
    }
    .st-key-hero_actions button:disabled:hover,
    .st-key-hero_actions_second button:disabled:hover {
        transform: none;
        border-color: rgba(255, 255, 255, 0.78) !important;
        color: rgba(255, 255, 255, 0.92) !important;
    }
    .st-key-support_us {
        position: fixed;
        top: 16px;
        right: 16px;
        z-index: 1000000;
        width: max-content;
    }
    .st-key-online_users {
        position: fixed;
        top: 16px;
        left: 16px;
        z-index: 1000000;
    }
    .st-key-disclaimer_button {
        position: fixed;
        top: 16px;
        right: 132px;
        z-index: 1000000;
        width: max-content;
    }
    .st-key-about_button {
        position: fixed;
        top: 16px;
        right: 250px;
        z-index: 1000000;
        width: max-content;
    }
    .st-key-faq_button {
        position: fixed;
        top: 16px;
        right: 340px;
        z-index: 1000000;
        width: max-content;
    }
    .st-key-auth_button {
        position: fixed;
        top: 16px;
        right: 418px;
        z-index: 1000000;
    }
    .st-key-auth_name button {
        min-height: 36px;
        display: flex;
        align-items: center;
        padding: 0 14px;
        border: 1px solid rgba(255, 255, 255, 0.22);
        border-radius: 9999px;
        background: rgba(18, 8, 6, 0.65);
        color: rgba(255, 255, 255, 0.92);
        font: 600 11.5px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        box-shadow:
            0 4px 16px rgba(0, 0, 0, 0.4),
            inset 0 1px 1px rgba(255, 255, 255, 0.15);
        backdrop-filter: blur(16px);
        -webkit-backdrop-filter: blur(16px);
        cursor: pointer;
        white-space: nowrap;
    }
    .st-key-auth_name {
        position: fixed;
        top: 16px;
        right: 418px;
        z-index: 1000000;
        width: max-content;
        height: 36px;
    }
    .st-key-auth_expanded {
        position: fixed;
        top: 58px;
        right: 418px;
        z-index: 1000000;
        width: 180px;
        padding: 8px;
        border: 1px solid rgba(255, 255, 255, 0.22);
        border-radius: 16px;
        background: rgba(18, 8, 6, 0.88);
        box-shadow: 0 12px 32px rgba(0, 0, 0, 0.42);
        backdrop-filter: blur(16px);
        -webkit-backdrop-filter: blur(16px);
        animation: auth-expand-down 180ms ease-out;
    }
    .st-key-auth_expanded button {
        width: 100%;
        min-height: 36px;
        border: none;
        background: transparent;
        color: rgba(255, 255, 255, 0.92);
        font: 600 11.5px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        border-radius: 8px;
    }
    .st-key-auth_expanded [data-testid="stElementContainer"] {
        width: 100% !important;
    }
    @keyframes auth-expand-down {
        from {
            opacity: 0;
            transform: translateY(-8px);
        }
        to {
            opacity: 1;
            transform: translateY(0);
        }
    }
    .st-key-support_us .qosh-support-trigger {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        height: 36px;
        min-height: 36px;
        padding: 0 14px;
        border: 1px solid rgba(255, 255, 255, 0.22) !important;
        border-radius: 9999px;
        background: rgba(18, 8, 6, 0.65) !important;
        color: rgba(255, 255, 255, 0.92) !important;
        font: 600 11.5px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        box-shadow:
            0 4px 16px rgba(0, 0, 0, 0.4),
            inset 0 1px 1px rgba(255, 255, 255, 0.15);
        backdrop-filter: blur(16px);
        -webkit-backdrop-filter: blur(16px);
        cursor: pointer;
        white-space: nowrap;
        flex-wrap: nowrap;
        transition: border-color 180ms ease, color 180ms ease, transform 180ms ease;
    }
    .st-key-online_users button {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        height: 36px;
        min-height: 36px;
        padding: 0 14px;
        border: 1px solid rgba(255, 255, 255, 0.22) !important;
        border-radius: 9999px;
        background: rgba(18, 8, 6, 0.65) !important;
        color: rgba(255, 255, 255, 0.92) !important;
        font: 600 11.5px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        box-shadow:
            0 4px 16px rgba(0, 0, 0, 0.4),
            inset 0 1px 1px rgba(255, 255, 255, 0.15);
        backdrop-filter: blur(16px);
        -webkit-backdrop-filter: blur(16px);
        cursor: default;
        white-space: nowrap;
        opacity: 1 !important;
        filter: none !important;
    }
    .st-key-online_users button p {
        display: block;
        margin: 0;
        font-size: 11.5px;
        font-weight: 600;
        line-height: 1;
    }
    .st-key-online_users button::before {
        content: "🟢";
        font-size: 11px;
        line-height: 1;
        animation: online-dot-pulse 1.6s ease-in-out infinite;
    }
    @keyframes online-dot-pulse {
        0%, 100% { opacity: 1; transform: scale(1); }
        50% { opacity: 0.65; transform: scale(0.85); }
    }
    .qosh-support-heart {
        font-size: 12px;
        line-height: 1;
        animation: support-heart-pulse 1.6s ease-in-out infinite;
    }
    .st-key-disclaimer_button .qosh-disclaimer-trigger,
    .st-key-about_button a,
    .st-key-faq_button a,
    .st-key-auth_button button {
        height: 36px;
        min-height: 36px;
        padding: 0 14px;
        border: 1px solid rgba(255, 255, 255, 0.22);
        border-radius: 9999px;
        background: rgba(18, 8, 6, 0.65);
        color: rgba(255, 255, 255, 0.92);
        font: 600 11.5px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        box-shadow:
            0 4px 16px rgba(0, 0, 0, 0.4),
            inset 0 1px 1px rgba(255, 255, 255, 0.15);
        backdrop-filter: blur(16px);
        -webkit-backdrop-filter: blur(16px);
        white-space: nowrap;
        transition: border-color 180ms ease, color 180ms ease, transform 180ms ease;
    }
    .st-key-about_button a,
    .st-key-faq_button a {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        text-decoration: none;
    }
    .st-key-support_us .qosh-support-trigger:hover,
    .st-key-disclaimer_button .qosh-disclaimer-trigger:hover,
    .st-key-about_button a:hover,
    .st-key-faq_button a:hover {
        border-color: rgba(251, 191, 36, 0.5) !important;
        color: #fde68a !important;
        transform: translateY(-1px) !important;
    }
    .st-key-auth_button button:hover {
        border-color: rgba(251, 191, 36, 0.5) !important;
        color: #fde68a !important;
        transform: translateY(-1px) !important;
    }
    @keyframes support-heart-pulse {
        0%, 100% { transform: scale(1); }
        50% { transform: scale(1.12); }
    }
    .st-key-minimize_stock_recommendation button,
    .st-key-minimize_company_screener button,
    .st-key-minimize_market_overview button,
    .st-key-minimize_stock_comparison button,
    .st-key-minimize_profile button,
    .st-key-minimize_auth button {
        width: 22px;
        min-width: 22px;
        height: 22px;
        min-height: 22px;
        padding: 0;
        border-radius: 50%;
        background: #f6c344;
        border: 1px solid rgba(92, 67, 0, 0.28);
        color: #5f4800;
        font-size: 1.05rem;
        font-weight: 800;
        line-height: 1;
        box-shadow:
            inset 0 1px 0 rgba(255, 255, 255, 0.55),
            0 2px 5px rgba(0, 0, 0, 0.18);
        transition: filter 150ms ease, transform 150ms ease;
    }
    .st-key-minimize_stock_recommendation,
    .st-key-minimize_company_screener,
    .st-key-minimize_market_overview,
    .st-key-minimize_stock_comparison,
    .st-key-minimize_profile,
    .st-key-minimize_auth {
        position: absolute;
        top: 18px;
        right: 18px;
        z-index: 100;
    }
    [data-testid="stDialog"] > div {
        position: relative;
    }
    .st-key-minimize_stock_recommendation button:hover,
    .st-key-minimize_company_screener button:hover,
    .st-key-minimize_market_overview button:hover,
    .st-key-minimize_stock_comparison button:hover,
    .st-key-minimize_profile button:hover,
    .st-key-minimize_auth button:hover {
        filter: brightness(1.08);
        transform: scale(1.08);
    }
    .qosh-support-dialog,
    .qosh-disclaimer-dialog {
        position: fixed;
        width: min(500px, calc(100vw - 32px));
        max-height: calc(100dvh - 32px);
        padding: 32px;
        border: 0;
        border-radius: 16px;
        background: #171513;
        color: #fafafa;
        text-align: center;
        box-sizing: border-box;
    }
    .qosh-support-dialog::backdrop,
    .qosh-disclaimer-dialog::backdrop {
        background: rgba(0, 0, 0, 0.65);
    }
    .qosh-support-dialog h2,
    .qosh-disclaimer-dialog h2 {
        margin: 0 0 24px;
        font-size: 1.6rem;
    }
    .qosh-support-dialog p,
    .qosh-disclaimer-dialog p {
        margin: 0 0 20px;
    }
    .qosh-disclaimer-dialog {
        text-align: left;
    }
    .qosh-support-dialog img {
        display: block;
        width: min(280px, 100%);
        height: auto;
        margin: 0 auto 20px;
    }
    .qosh-support-close,
    .qosh-disclaimer-close {
        position: absolute;
        top: 18px;
        right: 18px;
        width: 22px;
        height: 22px;
        padding: 0;
        border: 1px solid rgba(92, 67, 0, 0.28);
        border-radius: 50%;
        background: #f6c344;
        color: #5f4800;
        font-size: 1.05rem;
        font-weight: 800;
        line-height: 1;
        cursor: pointer;
    }
    .qosh-support-download {
        display: inline-block;
        padding: 0.5rem 1rem;
        border-radius: 0.5rem;
        background: #ff4b4b;
        color: white !important;
        text-decoration: none !important;
        font-weight: 600;
    }
    .qosh-support-dialog .qosh-support-caption {
        margin: 16px 0 0;
        color: #aaa;
        font-size: 0.8rem;
    }
    @media (max-width: 640px) {
        .st-key-hero_actions { top: 68%; gap: 0.55rem; }
        .st-key-hero_actions_second {
            top: calc(83% + 120px);
            gap: 0.55rem;
        }
        .st-key-hero_actions div[data-testid="stButton"] > button {
            min-height: 2.9rem;
            padding: 0.2rem 1.1rem;
            font-size: 0.9rem;
        }
        .st-key-hero_actions_second div[data-testid="stButton"] > button {
            min-height: 2.9rem;
            padding: 0.2rem 1.1rem;
            font-size: 0.9rem;
        }
        .st-key-hero_actions_second button:disabled {
            padding: 0.2rem 1.1rem !important;
            font-size: 0.9rem !important;
        }
    }
    @media (max-width: 800px) {
        .st-key-hero_actions,
        .st-key-hero_actions_second {
            gap: 0.55rem;
        }
        .st-key-hero_actions div[data-testid="stButton"] > button,
        .st-key-hero_actions_second div[data-testid="stButton"] > button {
            padding: 0.2rem 0.75rem;
            font-size: 0.85rem;
        }
    }
    .market-kicker {
        color: var(--market-green);
        font: 700 0.76rem "Courier New", monospace;
        letter-spacing: 0.08em;
        text-transform: uppercase;
    }
    .barber-pole {
        width: 18px;
        height: 46px;
        border: 1px solid #c8d0ca;
        background: repeating-linear-gradient(135deg, var(--market-red) 0 7px, white 7px 14px, var(--market-blue) 14px 21px);
    }
    .station-stamp {
        color: var(--market-red);
        font: 700 0.75rem "Courier New", monospace;
        text-align: right;
    }
    .track-index { color: var(--market-red); font: 700 0.9rem "Courier New", monospace; }
    .on-air-label { color: var(--market-red); font: 700 0.76rem "Courier New", monospace; text-transform: uppercase; }
    .stButton > button[kind="primary"] {
        background: var(--market-green);
        border: 1px solid var(--market-green);
        color: white;
        font-weight: 700;
    }
    .stButton > button[kind="primary"]:hover { background: var(--market-ink); border-color: var(--market-ink); }
    .st-key-market_selector [data-testid="stPills"] button,
    .st-key-overview_market_selector [data-testid="stPills"] button {
        min-height: 2.6rem;
        padding: 0.55rem 1.1rem;
        background: rgba(255, 255, 255, 0.22);
        backdrop-filter: blur(12px) saturate(140%);
        -webkit-backdrop-filter: blur(12px) saturate(140%);
        border: 1px solid rgba(45, 113, 88, 0.32);
        border-radius: 999px;
        color: var(--market-ink);
        font-weight: 700;
        box-shadow: 0 6px 18px rgba(32, 43, 42, 0.12), inset 0 1px 0 rgba(255, 255, 255, 0.65);
    }
    .st-key-market_selector [data-testid="stPills"] button:hover,
    .st-key-market_selector [data-testid="stPills"] button[aria-pressed="true"],
    .st-key-overview_market_selector [data-testid="stPills"] button:hover,
    .st-key-overview_market_selector [data-testid="stPills"] button[aria-pressed="true"] {
        background: rgba(45, 113, 88, 0.18);
        border-color: var(--market-green);
        color: var(--market-green);
    }
    .st-key-stock_screener {
        padding: 3.5rem 5vw;
        background: rgba(244, 246, 242, 0.96);
        color: var(--market-ink);
    }
    .st-key-stock_screener h2,
    .st-key-stock_screener h3,
    .st-key-stock_screener [data-testid="stMarkdownContainer"] p {
        color: var(--market-ink);
    }
    .stock-identity {
        display: flex;
        align-items: center;
        gap: 10px;
        min-height: 56px;
        margin: 0;
    }
    .stock-identity img {
        width: 56px;
        height: 56px;
        object-fit: contain;
        flex: 0 0 56px;
    }
    .stock-identity span {
        font-size: 1.35rem;
        font-weight: 650;
        line-height: 1.2;
        letter-spacing: -0.02em;
    }
    [data-testid="stDialog"] {
        background: transparent !important;
        background-color: transparent !important;
        backdrop-filter: none !important;
        -webkit-backdrop-filter: none !important;
        filter: none !important;
        opacity: 0;
        transform: translateY(26px) scale(0.72);
        transform-origin: 50% 70%;
        animation: mac-window-open 520ms cubic-bezier(0.16, 1, 0.3, 1);
        animation-fill-mode: both;
        will-change: opacity, transform, filter;
    }
    [data-testid="stDialog"] section[role="dialog"],
    body:has([data-testid="stDialog"]) [data-testid="stApp"],
    body:has([data-testid="stDialog"]) [data-testid="stApp"] > * {
        backdrop-filter: none !important;
        -webkit-backdrop-filter: none !important;
        filter: none !important;
    }
    [data-testid="stDialog"][data-entering] {
        animation: mac-window-open 520ms cubic-bezier(0.16, 1, 0.3, 1) !important;
        animation-fill-mode: both !important;
    }
    @keyframes mac-window-open {
        0% {
            opacity: 0;
            transform: translateY(26px) scale(0.72);
        }
        58% {
            opacity: 1;
            transform: translateY(-4px) scale(1.025);
        }
        78% {
            transform: translateY(2px) scale(0.992);
        }
        100% {
            opacity: 1;
            transform: translateY(0) scale(1);
        }
    }
    @media (prefers-reduced-motion: reduce) {
        [data-testid="stDialog"] {
            opacity: 1;
            transform: none;
            filter: none;
            animation: none;
        }
    }
    @media (max-width: 760px) {
        .qosh-scroll-cue {
            display: none;
        }
        .st-key-about_section {
            min-height: auto;
            padding: 72px 22px 84px;
        }
        .qosh-about-intro {
            margin-bottom: 38px;
        }
        .qosh-about-grid {
            grid-template-columns: 1fr;
        }
        .qosh-about-card {
            min-height: 0;
        }
        .st-key-faq_section {
            min-height: auto;
            padding: 64px 20px 84px;
        }
        .qosh-faq-item {
            padding: 16px;
        }
    }
    </style>
    """.replace("__MARKET_BACKGROUND__", market_background),
    unsafe_allow_html=True,
)

with st.container(key="market_hero"):
    st.markdown('<div class="qosh-wordmark">Qosh</div>', unsafe_allow_html=True)
    st.markdown('<div class="qosh-tagline">For Anything Stocks</div>', unsafe_allow_html=True)
    st.markdown(
        """
        <div class="qosh-scroll-cue" aria-hidden="true">
            <span>Scroll</span>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"
                 stroke-width="2">
                <path d="M12 5v14M5 12l7 7 7-7"></path>
            </svg>
        </div>
        """,
        unsafe_allow_html=True,
    )
    with st.container(key="hero_actions", horizontal=True):
        generate_clicked = st.button("Stock Recommendation", type="primary", icon="✨")
        screener_clicked = st.button("Stock Screener", type="primary")
        overview_clicked = st.button("Market Overview", type="primary")
        comparison_clicked = st.button("Stock Comparison", type="primary")
    with st.container(key="hero_actions_second", horizontal=True):
        ai_stocks_clicked = st.button(
            "✨ AI Stocks Q&A",
            key="ai_stocks_qa",
            icon="🔒",
            disabled=True,
            help="Paid Feature - Coming Soon",
        )
        industry_screener_clicked = st.button(
            "Industry Screener",
            key="industry_screener",
            icon="🔒",
            disabled=True,
            help="Paid Feature - Coming Soon",
        )
        market_heatmap_clicked = st.button(
            "Market Heatmap",
            key="market_heatmap",
            icon="🔒",
            disabled=True,
            help="Paid Feature - Coming Soon",
        )
        watchlist_clicked = st.button(
            "Personal Watchlist",
            key="personal_watchlist",
            icon="🔒",
            disabled=True,
            help="Paid Feature - Coming Soon",
        )

with st.container(key="about_section"):
    st.markdown(
        """
        <section id="qosh-about">
            <div class="qosh-about-intro">
                <p class="qosh-about-kicker">Welcome to</p>
                <h2>Qosh — stocks, without the noise</h2>
                <p class="qosh-about-copy">
                    Qosh is a stock discovery and research workspace for India and the
                    United States. It brings stock recommendations, company screening,
                    market context and side-by-side comparisons into one focused experience.
                </p>
            </div>
            <div class="qosh-about-grid">
                <article class="qosh-about-card">
                    <span class="qosh-about-icon">🇮🇳 🇺🇸</span>
                    <h3>India &amp; US coverage</h3>
                    <p>Explore opportunities across two major markets from one simple, consistent interface.</p>
                </article>
                <article class="qosh-about-card">
                    <span class="qosh-about-icon">📊</span>
                    <h3>Research tools</h3>
                    <p>Screen companies, compare stocks and review market trends without jumping between tabs.</p>
                </article>
                <article class="qosh-about-card">
                    <span class="qosh-about-icon">✨</span>
                    <h3>A clearer experience</h3>
                    <p>Move from a broad market view to a focused stock pick with the context you need.</p>
                </article>
            </div>
        </section>
        """,
        unsafe_allow_html=True,
    )

with st.container(key="faq_section"):
    st.markdown(
        """
        <section id="qosh-faq">
            <p class="qosh-faq-kicker">FAQ</p>
            <h2>Qosh, Explained</h2>
            <div class="qosh-faq-list">
                <details class="qosh-faq-item" open>
                    <summary>
                        What is Qosh?
                        <span class="qosh-faq-chevron" aria-hidden="true">⌄</span>
                    </summary>
                    <p>
                        Qosh is a stock discovery and research workspace for India and
                        the United States, combining recommendations, screening,
                        market context and comparisons.
                    </p>
                </details>
                <details class="qosh-faq-item">
                    <summary>
                        Which markets does Qosh support?
                        <span class="qosh-faq-chevron" aria-hidden="true">⌄</span>
                    </summary>
                    <p>
                        Qosh supports Indian and US stocks, with market-specific
                        recommendations and research tools for both.
                    </p>
                </details>
                <details class="qosh-faq-item">
                    <summary>
                        What can I do with the stock screener?
                        <span class="qosh-faq-chevron" aria-hidden="true">⌄</span>
                    </summary>
                    <p>
                        Search companies, review key financial ratios and compare
                        historical trends to narrow down stocks for further research.
                    </p>
                </details>
                <details class="qosh-faq-item">
                    <summary>
                        Is Qosh investment advice?
                        <span class="qosh-faq-chevron" aria-hidden="true">⌄</span>
                    </summary>
                    <p>
                        No. Qosh provides research and educational information only.
                        Always do your own research and consult a qualified professional
                        before making investment decisions.
                    </p>
                </details>
                <details class="qosh-faq-item">
                    <summary>
                        Do I need an account to use Qosh?
                        <span class="qosh-faq-chevron" aria-hidden="true">⌄</span>
                    </summary>
                    <p>
                        You need an account to generate stock recommendations. The
                        screener, market overview and stock comparison are available
                        without signing up.
                    </p>
                </details>
                <details class="qosh-faq-item">
                    <summary>
                        Where does Qosh get its market information?
                        <span class="qosh-faq-chevron" aria-hidden="true">⌄</span>
                    </summary>
                    <p>
                        Market and historical information is retrieved from public
                        financial data sources and may be delayed or incomplete.
                    </p>
                </details>
            </div>
        </section>
        """,
        unsafe_allow_html=True,
    )

@st.fragment(run_every=30)
def render_online_presence():
    online_count, online_error = get_online_user_count()
    if online_count is not None:
        st.session_state["last_online_count"] = online_count
    elif st.session_state.get("last_online_count") is not None:
        online_count = st.session_state["last_online_count"]
    if online_error:
        st.error(online_error)
    st.button(
        f"{online_count} online" if online_count is not None else "DB unavailable",
        key="online_users",
        disabled=True,
    )


render_online_presence()
with st.container(key="disclaimer_button"):
    st.html(
        """
        <button type="button" class="qosh-disclaimer-trigger" aria-haspopup="dialog">
            ⚠️ Disclaimer
        </button>
        <dialog class="qosh-disclaimer-dialog" aria-labelledby="qosh-disclaimer-title">
            <button type="button" class="qosh-disclaimer-close" aria-label="Close">×</button>
            <h2 id="qosh-disclaimer-title">Disclaimer</h2>
            <p>qosh.streamlit.app is not a SEBI-regulated entity. The recommendations,
               screener data, charts, ratios, and news analysis are for informational purposes
               only and do not constitute investment advice.</p>
            <p>Please conduct your own research and consult a SEBI-registered adviser before
               making investment decisions.</p>
        </dialog>
        <script>
        (() => {
            const trigger = document.querySelector(".qosh-disclaimer-trigger");
            const dialog = document.querySelector(".qosh-disclaimer-dialog");
            const close = document.querySelector(".qosh-disclaimer-close");
            trigger.onclick = () => dialog.showModal();
            close.onclick = () => dialog.close();
        })();
        </script>
        """,
        unsafe_allow_javascript=True,
    )
with st.container(key="about_button"):
    st.html('<a href="#qosh-about">ℹ️ About</a>')
with st.container(key="faq_button"):
    st.html('<a href="#qosh-faq">❓ FAQ</a>')


@st.fragment
def render_account_menu(auth_user: dict):
    auth_menu_open = st.session_state.get("auth_menu_open", False)
    auth_name_clicked = st.button(
        f"Hi, {auth_user['name']}",
        key="auth_name",
        icon=auth_user.get("avatar", user_profiles.DEFAULT_AVATAR),
    )
    if auth_name_clicked:
        auth_menu_open = not auth_menu_open
        st.session_state["auth_menu_open"] = auth_menu_open
    if auth_menu_open:
        with st.container(key="auth_expanded"):
            if st.button("Logout", key="auth_logout"):
                try:
                    auth_sessions.revoke(get_qosh_database(), st.session_state["auth_session_hash"])
                except (PyMongoError, RuntimeError) as error:
                    st.error(f"Could not log out: {error}")
                else:
                    st.session_state.pop("auth_user", None)
                    st.session_state.pop("auth_session_hash", None)
                    st.session_state.pop("recommendation", None)
                    st.session_state.pop("recommendation_market", None)
                    st.session_state.pop("recommendation_delivery_notice", None)
                    st.session_state.pop("profile_save_notice", None)
                    st.session_state.pop("profile_login_required", None)
                    st.session_state["auth_logged_out"] = True
                    st.session_state["auth_menu_open"] = False
                    st.session_state["active_dialog"] = None
                    clear_auth_from_browser()
                    st.rerun()
            if st.button("Profile", key="auth_profile"):
                for key in ("profile_name", "profile_email", "profile_location",
                            "profile_interests", "profile_avatar"):
                    st.session_state.pop(key, None)
                st.session_state.pop("profile_save_notice", None)
                st.session_state["auth_menu_open"] = False
                st.session_state["active_dialog"] = "profile"
                st.rerun()
            try:
                quota = recommendation_quota.get_status(get_qosh_database(), auth_user["id"])
            except (PyMongoError, RuntimeError) as error:
                st.error(f"Could not load recommendation keys: {error}")
                remaining_keys = "?"
            else:
                remaining_keys = str(quota.available)
            st.button(
                f"Purchase key ({remaining_keys}/3)",
                key="auth_purchase_key",
                icon="🔑",
                disabled=True,
                help="Key purchases are under development.",
            )
        st.html(
            """
            <script>
            (() => {
                if (window.qoshAccountOutsideClick) {
                    document.removeEventListener("click", window.qoshAccountOutsideClick);
                }
                const dismiss = (event) => {
                    const menu = document.querySelector(".st-key-auth_expanded");
                    const trigger = document.querySelector(".st-key-auth_name");
                    if (!event.isTrusted || !menu || !trigger ||
                        menu.contains(event.target) || trigger.contains(event.target)) {
                        return;
                    }
                    document.removeEventListener("click", dismiss);
                    delete window.qoshAccountOutsideClick;
                    setTimeout(() => trigger.querySelector("button")?.click(), 0);
                };
                window.qoshAccountOutsideClick = dismiss;
                document.addEventListener("click", dismiss);
            })();
            </script>
            """,
            unsafe_allow_javascript=True,
        )


restore_auth_from_browser()
auth_user = st.session_state.get("auth_user")
if auth_user:
    render_account_menu(auth_user)
else:
    auth_clicked = st.button(
        "Login / Sign Up",
        key="auth_button",
    )
    if auth_clicked:
        st.session_state.pop("recommendation_login_required", None)
        st.session_state["active_dialog"] = "auth"
qr_path = Path(__file__).resolve().parent / "assets" / "qr.jpg"
qr_data = base64.b64encode(qr_path.read_bytes()).decode("ascii")
with st.container(key="support_us"):
    st.html(
        f"""
        <button type="button" class="qosh-support-trigger" aria-haspopup="dialog">
            <span class="qosh-support-heart" aria-hidden="true">❤️</span> Support us
        </button>
        <dialog class="qosh-support-dialog" aria-labelledby="qosh-support-title">
            <button type="button" class="qosh-support-close" aria-label="Close">×</button>
            <h2 id="qosh-support-title">Support Qosh</h2>
            <p>Help keep Qosh running smoothly. You can support the project with
               any amount using the QR code below.</p>
            <img src="data:image/jpeg;base64,{qr_data}" alt="Support Qosh payment QR code">
            <a class="qosh-support-download" href="#" download="qosh-support-qr.jpg">Download QR Code</a>
            <p class="qosh-support-caption">Save it and scan with any UPI app.</p>
        </dialog>
        <script>
        (() => {{
            const trigger = document.querySelector(".qosh-support-trigger");
            const dialog = document.querySelector(".qosh-support-dialog");
            const close = document.querySelector(".qosh-support-close");
            const download = document.querySelector(".qosh-support-download");
            trigger.onclick = () => dialog.showModal();
            close.onclick = () => dialog.close();
            download.onclick = (event) => {{
                event.preventDefault();
                const link = document.createElement("a");
                link.href = dialog.querySelector("img").src;
                link.download = "qosh-support-qr.jpg";
                document.body.appendChild(link);
                link.click();
                link.remove();
            }};
        }})();
        </script>
        """,
        unsafe_allow_javascript=True,
    )



@st.cache_data(ttl=3600, show_spinner=False)
def fetch_historical_prices(ticker: str) -> dict:
    headers = {"User-Agent": "Mozilla/5.0"}
    params = {"range": "1y", "interval": "1d", "events": "history"}
    last_error = None

    for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
        try:
            response = requests.get(
                f"https://{host}/v8/finance/chart/{ticker}",
                params=params,
                headers=headers,
                timeout=12,
            )
            response.raise_for_status()
            payload = response.json()
            result = payload["chart"]["result"][0]
            timestamps = result["timestamp"]
            quote = result["indicators"]["quote"][0]
            adjusted = result["indicators"].get("adjclose", [{}])[0].get("adjclose")
            closes = adjusted or quote["close"]
            points = [
                {
                    "timestamp": datetime.fromtimestamp(timestamp, timezone.utc),
                    "close": close,
                }
                for timestamp, close in zip(timestamps, closes)
                if close is not None
            ]
            if not points:
                raise ValueError("No historical prices returned")
            return {
                "currency": result["meta"].get("currency", ""),
                "points": points,
            }
        except (
            requests.RequestException,
            KeyError,
            IndexError,
            TypeError,
            ValueError,
        ) as error:
            last_error = error

    raise RuntimeError(f"Could not fetch historical prices for {ticker}: {last_error}")


@st.cache_data(ttl=3600, show_spinner=False)
def company_logo_url(company_name: str, ticker: str) -> str:
    logo_slugs = {
        "AAPL": "apple",
        "MSFT": "microsoft",
        "NVDA": "nvidia",
        "AMZN": "amazon",
        "JPM": "jpmorgan-chase",
        "RELIANCE.NS": "reliance",
        "TCS.NS": "tata-consultancy",
        "HDFCBANK.NS": "hdfc",
        "INFY.NS": "infosys",
        "ICICIBANK.NS": "icici-bank",
    }
    if ticker in logo_slugs:
        return f"https://s3-symbol-logo.tradingview.com/{logo_slugs[ticker]}--big.svg"

    if ticker:
        try:
            response = requests.get(
                f"https://finance.yahoo.com/quote/{ticker}/",
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=8,
            )
            response.raise_for_status()
            match = re.search(
                rf'"symbol":"{re.escape(ticker)}".{{0,30000}}?logoUrl\\?":\\?"([^"\\]+)',
                response.text,
                re.DOTALL,
            )
            if match:
                return match.group(1)
        except requests.RequestException:
            pass

    initials = quote(company_name or ticker or "Stock")
    return (
        "https://ui-avatars.com/api/"
        f"?name={initials}&background=202b2a&color=ffffff&size=128&bold=true"
    )


def load_comparison_data(symbols: list[str], names: dict[str, str]) -> tuple[dict, list[str]]:
    comparison = {}
    errors = []

    def fetch(symbol: str) -> tuple[str, dict]:
        history = fetch_historical_prices(symbol)
        ratios = fetch_stock_ratios(symbol)
        return symbol, {"history": history, "ratios": ratios}

    with ThreadPoolExecutor(max_workers=len(symbols)) as executor:
        futures = [executor.submit(fetch, symbol) for symbol in symbols]
        for future in futures:
            try:
                symbol, data = future.result()
                comparison[symbol] = {
                    "name": names[symbol],
                    **data,
                }
            except (RuntimeError, requests.RequestException, KeyError, TypeError, ValueError) as error:
                errors.append(str(error))

    return comparison, errors


@st.cache_data(ttl=3600, show_spinner=False)
def search_companies(query: str) -> list[dict]:
    response = requests.get(
        "https://query2.finance.yahoo.com/v1/finance/search",
        params={"q": query, "quotesCount": 8, "newsCount": 0},
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=12,
    )
    response.raise_for_status()
    payload = response.json()
    return [
        {
            "symbol": quote["symbol"],
            "name": quote.get("longname") or quote.get("shortname") or quote["symbol"],
            "exchange": quote.get("exchDisp") or quote.get("exchange") or "",
        }
        for quote in payload.get("quotes", [])
        if quote.get("quoteType") == "EQUITY" and quote.get("symbol")
    ]


def resolve_recommendation_ticker(company_name: str, suggested_ticker: str, market: str) -> str:
    if company_name.strip().casefold() == "string":
        raise RuntimeError(
            "The AI model returned a placeholder instead of a company name. "
            "Try again or choose another AI model."
        )

    def normalized_name(name: str) -> tuple[str, str]:
        words = re.findall(r"[a-z0-9]+", name.casefold())
        suffixes = {
            "limited": "limited", "ltd": "limited",
            "inc": "inc", "incorporated": "inc",
            "corporation": "corp", "corp": "corp", "plc": "plc",
        }
        suffix = suffixes[words.pop()] if words and words[-1] in suffixes else ""
        return " ".join(words), suffix

    company_key, company_suffix = normalized_name(company_name)
    if not company_key:
        raise RuntimeError("The recommended company name is missing.")
    try:
        results = search_companies(company_name)
    except (requests.RequestException, KeyError, TypeError, ValueError) as error:
        raise RuntimeError("Could not verify the recommended company with Yahoo Finance.") from error

    us_exchanges = {"NASDAQ", "NYSE", "NYSE AMERICAN", "NYSE ARCA", "AMEX"}
    candidates = set()
    for result in results:
        result_key, result_suffix = normalized_name(result["name"])
        if result_key != company_key or (company_suffix and result_suffix and company_suffix != result_suffix):
            continue
        symbol = result["symbol"].upper()
        if (
            (market == "India" and symbol.endswith(".NS"))
            or (market == "United States" and result["exchange"].upper() in us_exchanges)
        ):
            candidates.add(symbol)
    if len(candidates) == 1:
        return next(iter(candidates))
    if len(candidates) > 1 and suggested_ticker.strip().upper() in candidates:
        return suggested_ticker.strip().upper()
    raise RuntimeError(
        f"Could not uniquely verify a {market} ticker for {company_name}. "
        "Try generating another recommendation or search for the company in Stock Screener."
    )


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_stock_ratios(ticker: str) -> dict:
    response = requests.get(
        f"https://finance.yahoo.com/quote/{ticker}/",
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=12,
    )
    response.raise_for_status()
    ratio_fields = (
        "trailingPE",
        "forwardPE",
        "priceToBook",
        "enterpriseToEbitda",
        "profitMargins",
        "revenueGrowth",
        "earningsGrowth",
        "beta",
        "dividendYield",
        "marketCap",
    )
    ratios = {}
    for field in ratio_fields:
        match = re.search(
            rf'{field}\\":\{{\\"raw\\":([^,\}}]+)',
            response.text,
        )
        if match:
            raw_value = match.group(1).strip('"')
            try:
                ratios[field] = float(raw_value)
            except ValueError:
                continue
    return ratios


@st.cache_data(ttl=1800, show_spinner=False)
def fetch_company_news(company_name: str, ticker: str) -> list[dict]:
    headers = {"User-Agent": "Mozilla/5.0"}
    response = requests.get(
        "https://query2.finance.yahoo.com/v1/finance/search",
        params={"q": company_name, "quotesCount": 1, "newsCount": 10},
        headers=headers,
        timeout=12,
    )
    response.raise_for_status()
    news = [
        {
            "title": item.get("title", "").strip(),
            "publisher": item.get("publisher", "Yahoo Finance"),
            "link": item.get("link", ""),
        }
        for item in response.json().get("news", [])
        if item.get("title")
    ]
    if news:
        return news

    google_news_url = (
        "https://news.google.com/rss/search"
        f"?q={company_name.replace(' ', '+')}+stock&hl=en-US&gl=US&ceid=US%3Aen"
    )
    response = requests.get(google_news_url, headers=headers, timeout=12)
    response.raise_for_status()
    root = ElementTree.fromstring(response.content)
    return [
        {
            "title": (item.findtext("title") or "").strip(),
            "publisher": (item.findtext("source") or "Google News").strip(),
            "link": (item.findtext("link") or "").strip(),
        }
        for item in root.findall("./channel/item")
        if item.findtext("title")
    ][:10]


def analyze_news_sentiment(headlines: list[dict]) -> dict:
    positive_terms = {
        "beat": 1.2,
        "bullish": 1.4,
        "dividend": 0.8,
        "expansion": 1.0,
        "gain": 1.0,
        "growth": 1.1,
        "partnership": 0.8,
        "profit": 1.1,
        "rally": 1.2,
        "record": 1.0,
        "strong": 1.0,
        "upgrade": 1.3,
    }
    negative_terms = {
        "cut": -1.0,
        "decline": -1.1,
        "downgrade": -1.3,
        "drop": -1.0,
        "fraud": -1.5,
        "lawsuit": -1.2,
        "loss": -1.2,
        "miss": -1.1,
        "plunge": -1.4,
        "probe": -1.1,
        "recession": -1.4,
        "slump": -1.2,
        "warning": -1.0,
        "weak": -1.0,
    }

    rows = []
    overall_score = 0.0
    for headline in headlines:
        searchable = headline["title"].casefold()
        matched = []
        score = 0.0
        for term, weight in positive_terms.items():
            if term in searchable:
                matched.append((term, weight))
                score += weight
        for term, weight in negative_terms.items():
            if term in searchable:
                matched.append((term, weight))
                score += weight

        if score > 0.35:
            label = "Positive"
        elif score < -0.35:
            label = "Negative"
        else:
            label = "Neutral"
        confidence = min(0.95, 0.45 + 0.15 * len(matched))
        overall_score += score
        rows.append(
            {
                "Headline": headline["title"],
                "Publisher": headline["publisher"],
                "Sentiment": label,
                "Confidence": f"{confidence:.0%}",
                "Link": headline["link"],
            }
        )

    if not rows:
        return {"label": "N/A", "score": 0.0, "rows": rows}
    average_score = overall_score / len(rows)
    if average_score > 0.35:
        label = "Positive"
    elif average_score < -0.35:
        label = "Negative"
    else:
        label = "Neutral"
    return {
        "label": label,
        "score": average_score,
        "rows": rows,
    }


MARKET_INDICES = {
    "India": {
        "^NSEI": "Nifty 50",
        "^NSEBANK": "Nifty Bank",
        "^CNXIT": "Nifty IT",
    },
    "United States": {
        "^GSPC": "S&P 500",
        "^DJI": "Dow Jones",
        "^IXIC": "Nasdaq",
    },
}


def extract_market_row(raw_value: object) -> float | None:
    if isinstance(raw_value, dict):
        raw_value = raw_value.get("raw")
    try:
        return float(raw_value)
    except (TypeError, ValueError):
        return None


@st.cache_data(ttl=300, show_spinner=False)
def fetch_us_market_movers() -> dict:
    categories = {
        "gainers": "day_gainers",
        "losers": "day_losers",
        "active": "most_actives",
    }
    movers = {}
    for category, screener_id in categories.items():
        response = requests.get(
            "https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved",
            params={
                "formatted": "true",
                "lang": "en-US",
                "region": "US",
                "scrIds": screener_id,
                "count": 250,
            },
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=12,
        )
        response.raise_for_status()
        result = response.json()["finance"]["result"][0]
        movers[category] = [
            {
                "ticker": quote["symbol"],
                "name": quote.get("shortName") or quote["symbol"],
                "price": extract_market_row(quote.get("regularMarketPrice")),
                "change": extract_market_row(quote.get("regularMarketChangePercent")),
                "volume": extract_market_row(quote.get("regularMarketVolume")),
            }
            for quote in result.get("quotes", [])
            if quote.get("symbol")
        ]
    return movers


@st.cache_data(ttl=300, show_spinner=False)
def fetch_india_market_movers() -> dict:
    session = requests.Session()
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Accept-Language": "en-US,en;q=0.9",
    }
    session.get("https://www.nseindia.com", headers=headers, timeout=12).raise_for_status()
    response = session.get(
        "https://www.nseindia.com/api/market-data-pre-open?key=ALL",
        headers=headers,
        timeout=12,
    )
    response.raise_for_status()
    payload = response.json()
    rows = []
    for item in payload.get("data", []):
        metadata = item.get("metadata", {})
        ticker = metadata.get("symbol")
        if ticker:
            rows.append(
                {
                    "ticker": ticker,
                    "name": ticker,
                    "price": metadata.get("lastPrice"),
                    "change": metadata.get("pChange"),
                    "volume": metadata.get("finalQuantity"),
                }
            )

    return {
        "gainers": sorted(rows, key=lambda row: row["change"] or 0, reverse=True),
        "losers": sorted(rows, key=lambda row: row["change"] or 0),
        "active": sorted(rows, key=lambda row: row["volume"] or 0, reverse=True),
        "breadth": {
            "advancers": payload.get("advances"),
            "decliners": payload.get("declines"),
            "unchanged": payload.get("unchanged"),
        },
    }


@st.cache_data(ttl=300, show_spinner=False)
def fetch_market_overview(market: str) -> dict:
    index_data = {}
    for ticker, name in MARKET_INDICES[market].items():
        history = fetch_historical_prices(ticker)
        points = history["points"]
        index_data[ticker] = {
            "name": name,
            "latest": points[-1]["close"],
            "change": calculate_return(points, 1),
            "points": points,
            "currency": history["currency"],
        }

    if market == "India":
        movers = fetch_india_market_movers()
    else:
        movers = fetch_us_market_movers()
        movers["breadth"] = {
            "advancers": len(movers["gainers"]),
            "decliners": len(movers["losers"]),
            "unchanged": None,
        }

    return {
        "indices": index_data,
        "movers": movers,
    }


def calculate_return(points: list[dict], days: int) -> float | None:
    if len(points) < 2:
        return None

    end = points[-1]
    cutoff = end["timestamp"] - timedelta(days=days)
    start = next(
        (point for point in reversed(points[:-1]) if point["timestamp"] <= cutoff),
        points[0],
    )
    if start["close"] == 0:
        return None
    return (end["close"] / start["close"] - 1) * 100


def format_percentage(value: float | None) -> str:
    return "N/A" if value is None else f"{value:+.2f}%"


def format_ratio(value: float | None, ratio_type: str) -> str:
    if value is None:
        return "N/A"
    if ratio_type == "percent":
        return f"{value * 100:.2f}%"
    if ratio_type == "compact":
        if abs(value) >= 1_000_000_000_000:
            return f"{value / 1_000_000_000_000:.2f}T"
        if abs(value) >= 1_000_000_000:
            return f"{value / 1_000_000_000:.2f}B"
        if abs(value) >= 1_000_000:
            return f"{value / 1_000_000:.2f}M"
    return f"{value:.2f}"


def render_minimize_control(key: str, target_selector: str):
    if st.button("×", key=key):
        st.session_state["closing_dialog"] = True
        st.session_state["close_animation_started"] = True
        render_dialog_close_animation(target_selector)


def render_dialog_close_animation(target_label: str):
    st.markdown(
        """
        <style>
        [data-testid="stDialog"] {
            animation: light-dialog-close 220ms cubic-bezier(0.4, 0, 1, 1) !important;
            animation-fill-mode: both !important;
            transform-origin: 50% 50%;
            will-change: opacity, transform;
        }
        @keyframes light-dialog-close {
            from {
                opacity: 1;
                transform: scale(1);
            }
            to {
                opacity: 0;
                transform: scale(0.94);
            }
        }
        @media (prefers-reduced-motion: reduce) {
            [data-testid="stDialog"] {
                animation: none !important;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    time.sleep(0.24)
    st.session_state["closing_dialog"] = False
    st.session_state["close_animation_started"] = False
    st.session_state["active_dialog"] = None
    st.rerun()


@st.dialog("Company Stock Screener", width="large", dismissible=False)
def company_screener_dialog():
    if (
        st.session_state.get("closing_dialog", False)
        and not st.session_state.get("close_animation_started", False)
    ):
        st.session_state["close_animation_started"] = True
        render_dialog_close_animation("Stock Screener")
    render_minimize_control(
        "minimize_company_screener",
        "Stock Screener",
    )
    st.caption("Search for a company to view trends, valuation, and key financial ratios.")
    search_query = st.text_input(
        "Company name or ticker",
        placeholder="e.g. Apple or Reliance",
        key="company_search_query",
    )

    if st.button("Search companies", type="primary"):
        if not search_query.strip():
            st.error("Enter a company name or ticker.")
        else:
            try:
                results = search_companies(search_query.strip())
                st.session_state["company_search_results"] = results
                if not results:
                    st.error("No equity companies found for that search.")
            except (requests.RequestException, KeyError, TypeError, ValueError) as error:
                st.error(f"Could not search companies: {error}")

    search_results = st.session_state.get("company_search_results", [])
    if search_results:
        result_symbols = [result["symbol"] for result in search_results]
        selected_symbol = st.selectbox(
            "Choose company",
            result_symbols,
            format_func=lambda symbol: next(
                (
                    f"{result['name']} ({symbol}) - {result['exchange']}"
                    for result in search_results
                    if result["symbol"] == symbol
                ),
                symbol,
            ),
            key="company_search_selection",
        )
        if st.button("Get stock data", type="primary"):
            try:
                with st.spinner("Loading stock history and ratios..."):
                    history = fetch_historical_prices(selected_symbol)
                    ratios = fetch_stock_ratios(selected_symbol)
                st.session_state["company_screener_data"] = {
                    "symbol": selected_symbol,
                    "history": history,
                    "ratios": ratios,
                }
            except (RuntimeError, requests.RequestException, KeyError, TypeError, ValueError) as error:
                st.error(f"Could not load stock data: {error}")

    screener_data = st.session_state.get("company_screener_data")
    if isinstance(screener_data, dict) and screener_data.get("symbol") == st.session_state.get(
        "company_search_selection"
    ):
        history = screener_data["history"]
        points = history["points"]
        ratios = screener_data["ratios"]
        selected_company = next(
            (
                result
                for result in search_results
                if result["symbol"] == screener_data["symbol"]
            ),
            {"name": screener_data["symbol"], "exchange": ""},
        )
        logo_columns = st.columns([1, 8], gap="small", vertical_alignment="center")
        logo_columns[0].image(
            company_logo_url(selected_company["name"], screener_data["symbol"]),
            width=56,
        )
        logo_columns[1].subheader(selected_company["name"])
        st.caption(f"{screener_data['symbol']} - {selected_company['exchange']}")

        trend_columns = st.columns(5)
        for column, (label, days) in zip(
            trend_columns,
            (("1D", 1), ("1W", 7), ("1M", 30), ("3M", 90), ("1Y", 365)),
        ):
            column.metric(label, format_percentage(calculate_return(points, days)))

        chart_period = st.selectbox(
            "Chart period",
            ("1M", "3M", "6M", "1Y"),
            key="company_screener_chart_period",
        )
        period_days = {"1M": 30, "3M": 90, "6M": 180, "1Y": 365}[chart_period]
        cutoff = points[-1]["timestamp"] - timedelta(days=period_days)
        chart_points = [point for point in points if point["timestamp"] >= cutoff]
        st.line_chart({"Close": [point["close"] for point in chart_points]})

        st.markdown("### Key ratios")
        ratio_specs = (
            ("PE Ratio (TTM)", "trailingPE", "ratio"),
            ("Forward PE", "forwardPE", "ratio"),
            ("Price / Book", "priceToBook", "ratio"),
            ("EV / EBITDA", "enterpriseToEbitda", "ratio"),
            ("Profit Margin", "profitMargins", "percent"),
            ("Revenue Growth", "revenueGrowth", "percent"),
            ("Earnings Growth", "earningsGrowth", "percent"),
            ("Beta", "beta", "ratio"),
            ("Dividend Yield", "dividendYield", "percent"),
            ("Market Cap", "marketCap", "compact"),
        )
        for row_start in range(0, len(ratio_specs), 5):
            ratio_columns = st.columns(5)
            for column, (label, field, ratio_type) in zip(
                ratio_columns,
                ratio_specs[row_start : row_start + 5],
            ):
                column.metric(label, format_ratio(ratios.get(field), ratio_type))

        st.markdown("### News sentiment")
        st.caption("Sentiment is estimated from recent headline wording.")
        if st.button("Analyze recent news", type="primary"):
            try:
                with st.spinner("Loading and analyzing recent news..."):
                    news = fetch_company_news(selected_company["name"], screener_data["symbol"])
                    sentiment = analyze_news_sentiment(news)
                st.session_state["company_news_sentiment"] = sentiment
                st.session_state["company_news_symbol"] = screener_data["symbol"]
            except (
                requests.RequestException,
                ElementTree.ParseError,
                KeyError,
                TypeError,
                ValueError,
            ) as error:
                st.error(f"Could not analyze news sentiment: {error}")

        sentiment = st.session_state.get("company_news_sentiment")
        if (
            isinstance(sentiment, dict)
            and st.session_state.get("company_news_symbol") == screener_data["symbol"]
        ):
            sentiment_columns = st.columns(3)
            sentiment_columns[0].metric("Overall sentiment", sentiment["label"])
            sentiment_columns[1].metric("Average score", f"{sentiment['score']:+.2f}")
            sentiment_columns[2].metric(
                "Headlines analyzed",
                len(sentiment["rows"]),
            )
            if sentiment["rows"]:
                st.dataframe(
                    sentiment["rows"],
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "Link": st.column_config.LinkColumn("Article"),
                    },
                )


@st.dialog("Stock Comparison", width="large", dismissible=False)
def stock_comparison_dialog():
    if (
        st.session_state.get("closing_dialog", False)
        and not st.session_state.get("close_animation_started", False)
    ):
        st.session_state["close_animation_started"] = True
        render_dialog_close_animation("Stock Comparison")
    render_minimize_control(
        "minimize_stock_comparison",
        "Stock Comparison",
    )
    st.caption("Search for companies and compare their historical performance and ratios.")

    search_query = st.text_input(
        "Company name or ticker",
        placeholder="e.g. Nvidia, Apple",
        key="comparison_search_query",
    )
    if st.button("Search companies", key="comparison_search", type="primary"):
        if not search_query.strip():
            st.error("Enter a company name or ticker.")
        else:
            try:
                results = search_companies(search_query.strip())
                st.session_state["comparison_search_results"] = results
                if not results:
                    st.error("No equity companies found for that search.")
            except (requests.RequestException, KeyError, TypeError, ValueError) as error:
                st.error(f"Could not search companies: {error}")

    search_results = st.session_state.get("comparison_search_results", [])
    if search_results:
        result_symbols = [result["symbol"] for result in search_results]
        selected_symbols = st.multiselect(
            "Companies to compare",
            result_symbols,
            format_func=lambda symbol: next(
                (
                    f"{result['name']} ({symbol}) - {result['exchange']}"
                    for result in search_results
                    if result["symbol"] == symbol
                ),
                symbol,
            ),
            key="comparison_company_selection",
            max_selections=5,
            placeholder="Choose 2-5 companies",
        )
        if st.button("Compare stocks", key="comparison_load", type="primary"):
            if len(selected_symbols) < 2:
                st.error("Select at least two companies.")
            else:
                names = {
                    result["symbol"]: result["name"]
                    for result in search_results
                    if result["symbol"] in selected_symbols
                }
                try:
                    with st.spinner("Loading comparison data..."):
                        comparison, errors = load_comparison_data(selected_symbols, names)
                    st.session_state["comparison_data"] = comparison
                    st.session_state["comparison_symbols"] = selected_symbols
                    st.session_state["comparison_errors"] = errors
                except (RuntimeError, requests.RequestException, KeyError, TypeError, ValueError) as error:
                    st.error(f"Could not load comparison data: {error}")

    selected_symbols = st.session_state.get("comparison_symbols", [])
    comparison = st.session_state.get("comparison_data", {})
    if selected_symbols and set(selected_symbols).issubset(comparison):
        for error in st.session_state.get("comparison_errors", []):
            st.error(error)

        st.markdown("### Historical returns")
        return_rows = []
        for symbol in selected_symbols:
            points = comparison[symbol]["history"]["points"]
            return_rows.append(
                {
                    "Stock": comparison[symbol]["name"],
                    "Ticker": symbol,
                    "1D": format_percentage(calculate_return(points, 1)),
                    "1W": format_percentage(calculate_return(points, 7)),
                    "1M": format_percentage(calculate_return(points, 30)),
                    "3M": format_percentage(calculate_return(points, 90)),
                    "1Y": format_percentage(calculate_return(points, 365)),
                }
            )
        st.dataframe(return_rows, hide_index=True, width="stretch")

        chart_period = st.selectbox(
            "Chart period",
            ("1M", "3M", "6M", "1Y"),
            key="comparison_chart_period",
        )
        period_days = {"1M": 30, "3M": 90, "6M": 180, "1Y": 365}[chart_period]
        all_dates = sorted(
            {
                point["timestamp"]
                for symbol in selected_symbols
                for point in comparison[symbol]["history"]["points"]
            }
        )
        cutoff = all_dates[-1] - timedelta(days=period_days)
        chart_dates = [date for date in all_dates if date >= cutoff]
        chart_rows = []
        period_starts = {
            symbol: next(
                (
                    point["close"]
                    for point in comparison[symbol]["history"]["points"]
                    if point["timestamp"] >= cutoff
                ),
                None,
            )
            for symbol in selected_symbols
        }
        for date in chart_dates:
            row = {"Date": date}
            for symbol in selected_symbols:
                points = comparison[symbol]["history"]["points"]
                prior_points = [point for point in points if point["timestamp"] <= date]
                first_close = period_starts[symbol]
                if prior_points and first_close:
                    row[comparison[symbol]["name"]] = (
                        prior_points[-1]["close"] / first_close * 100
                    )
            if len(row) == len(selected_symbols) + 1:
                chart_rows.append(row)

        st.caption("Normalized performance: each stock starts at 100.")
        if chart_rows:
            st.line_chart(
                chart_rows,
                x="Date",
                y=[comparison[symbol]["name"] for symbol in selected_symbols],
            )

        st.markdown("### Key ratios")
        ratio_rows = []
        for symbol in selected_symbols:
            ratios = comparison[symbol]["ratios"]
            ratio_rows.append(
                {
                    "Stock": comparison[symbol]["name"],
                    "Ticker": symbol,
                    "P/E": format_ratio(ratios.get("trailingPE"), "ratio"),
                    "Forward P/E": format_ratio(ratios.get("forwardPE"), "ratio"),
                    "P/B": format_ratio(ratios.get("priceToBook"), "ratio"),
                    "Profit Margin": format_ratio(ratios.get("profitMargins"), "percent"),
                    "Revenue Growth": format_ratio(ratios.get("revenueGrowth"), "percent"),
                    "Market Cap": format_ratio(ratios.get("marketCap"), "compact"),
                }
            )
        st.dataframe(ratio_rows, hide_index=True, width="stretch")


@st.dialog("Login / Sign Up", width="small", dismissible=False)
def auth_dialog():
    if (
        st.session_state.get("closing_dialog", False)
        and not st.session_state.get("close_animation_started", False)
    ):
        st.session_state["close_animation_started"] = True
        render_dialog_close_animation("Login / Sign Up")
    render_minimize_control(
        "minimize_auth",
        "Login / Sign Up",
    )
    if st.session_state.get("recommendation_login_required"):
        st.info("Log in or sign up to generate a stock recommendation.")
    if st.session_state.get("profile_login_required"):
        st.info("Log in to edit your profile.")

    signup_tab, login_tab = st.tabs(("Sign Up", "Login"))
    with signup_tab:
        with st.form("signup_form"):
            signup_name = st.text_input("Name", key="signup_name")
            signup_email = st.text_input("Email", key="signup_email")
            signup_password = st.text_input(
                "Password",
                type="password",
                key="signup_password",
            )
            signup_confirm = st.text_input(
                "Confirm password",
                type="password",
                key="signup_confirm",
            )
            signup_submitted = st.form_submit_button("Create account", type="primary")

        if signup_submitted:
            if signup_password != signup_confirm:
                st.error("Passwords do not match.")
            else:
                try:
                    user, error = register_user(
                        get_qosh_database(),
                        signup_name,
                        signup_email,
                        signup_password,
                    )
                except (PyMongoError, RuntimeError) as database_error:
                    st.error(f"Could not create account: {database_error}")
                else:
                    if error:
                        st.error(error)
                    elif user:
                        try:
                            start_user_session(user)
                        except (PyMongoError, RuntimeError) as session_error:
                            st.error(f"Account created, but login failed: {session_error}")
                        else:
                            st.success("Account created and logged in.")
                            st.rerun()

    with login_tab:
        with st.form("login_form"):
            login_email = st.text_input("Email", key="login_email")
            login_password = st.text_input(
                "Password",
                type="password",
                key="login_password",
            )
            login_submitted = st.form_submit_button("Login", type="primary")

        if login_submitted:
            try:
                user, error = authenticate_user(
                    get_qosh_database(),
                    login_email,
                    login_password,
                )
            except (PyMongoError, RuntimeError) as database_error:
                st.error(f"Could not login: {database_error}")
            else:
                if error:
                    st.error(error)
                elif user:
                    try:
                        start_user_session(user)
                    except (PyMongoError, RuntimeError) as session_error:
                        st.error(f"Could not start login session: {session_error}")
                    else:
                        st.success(f"Welcome back, {user['name']}!")
                        st.rerun()


@st.dialog("Profile", width="small", dismissible=False)
def profile_dialog():
    if (
        st.session_state.get("closing_dialog", False)
        and not st.session_state.get("close_animation_started", False)
    ):
        st.session_state["close_animation_started"] = True
        render_dialog_close_animation("Profile")
    render_minimize_control("minimize_profile", "Profile")

    user = st.session_state.get("auth_user")
    session_hash = st.session_state.get("auth_session_hash")
    try:
        database = get_qosh_database()
        verified_user = auth_sessions.load_user(database, session_hash) if session_hash else None
    except (PyMongoError, RuntimeError) as error:
        st.error(f"Could not load profile: {error}")
        return
    if not user or not verified_user or verified_user["id"] != user["id"]:
        st.session_state.pop("auth_user", None)
        st.session_state.pop("auth_session_hash", None)
        st.session_state["auth_logged_out"] = True
        st.session_state["profile_login_required"] = True
        st.session_state["active_dialog"] = "auth"
        clear_auth_from_browser()
        st.rerun()

    if st.session_state.pop("profile_save_notice", False):
        st.success("Profile saved.")
    st.caption("Choose an avatar and update your details.")
    current_interests = user_profiles.normalize_interests(verified_user.get("investment_interests", []))
    interest_options = list(dict.fromkeys((*user_profiles.INTERESTS, *current_interests)))
    with st.form("profile_form"):
        avatar = st.pills(
            "Avatar", user_profiles.AVATARS,
            default=verified_user.get("avatar", user_profiles.DEFAULT_AVATAR),
            key="profile_avatar",
        )
        name = st.text_input("Display name", value=verified_user["name"], max_chars=80, key="profile_name")
        st.text_input("Email", value=verified_user["email"], disabled=True, key="profile_email")
        location = st.text_input(
            "Location", value=verified_user.get("location", ""), max_chars=100, key="profile_location"
        )
        interests = st.pills(
            "Investment interests", interest_options, selection_mode="multi",
            default=current_interests, key="profile_interests",
        )
        submitted = st.form_submit_button("Save profile", type="primary")
    if submitted:
        try:
            fields = user_profiles.save(database, verified_user["id"], name, location, interests, avatar)
        except (ValueError, RuntimeError, PyMongoError) as error:
            st.error(f"Could not save profile: {error}")
        else:
            st.session_state["auth_user"] = {**verified_user, **fields}
            st.session_state["profile_save_notice"] = True
            st.rerun()


@st.dialog("Market Overview", width="large", dismissible=False)
def market_overview_dialog():
    if (
        st.session_state.get("closing_dialog", False)
        and not st.session_state.get("close_animation_started", False)
    ):
        st.session_state["close_animation_started"] = True
        render_dialog_close_animation("Market Overview")
    render_minimize_control(
        "minimize_market_overview",
        "Market Overview",
    )
    st.caption("Major indices, market breadth, gainers, losers, and most-active stocks.")
    overview_market = st.pills(
        "Market",
        ("India", "United States"),
        default=st.session_state.get("overview_market", "India"),
        format_func=lambda market: "🇮🇳 India" if market == "India" else "🇺🇸 US",
        key="overview_market_selector",
        selection_mode="single",
    )

    if st.button("Load market overview", type="primary"):
        try:
            with st.spinner("Loading market overview..."):
                overview = fetch_market_overview(overview_market)
            st.session_state["market_overview_data"] = overview
            st.session_state["market_overview_market"] = overview_market
            st.session_state["overview_market"] = overview_market
        except (
            requests.RequestException,
            KeyError,
            IndexError,
            TypeError,
            ValueError,
            RuntimeError,
        ) as error:
            st.error(f"Could not load market overview: {error}")

    if st.session_state.get("market_overview_market") != overview_market:
        return

    overview = st.session_state.get("market_overview_data")
    if not isinstance(overview, dict):
        return

    indices = overview["indices"]
    st.markdown("### Major indices")
    index_columns = st.columns(len(indices))
    for column, (ticker, index) in zip(index_columns, indices.items()):
        currency_symbol = {"USD": "$", "INR": "₹"}.get(index["currency"], "")
        column.metric(
            index["name"],
            f"{currency_symbol}{index['latest']:,.2f}",
            format_percentage(index["change"]),
        )

    selected_index = st.selectbox(
        "Index chart",
        list(indices),
        format_func=lambda ticker: indices[ticker]["name"],
        key="overview_index_selection",
    )
    index_points = indices[selected_index]["points"]
    chart_period = st.selectbox(
        "Chart period",
        ("1M", "3M", "6M", "1Y"),
        key="overview_chart_period",
    )
    period_days = {"1M": 30, "3M": 90, "6M": 180, "1Y": 365}[chart_period]
    cutoff = index_points[-1]["timestamp"] - timedelta(days=period_days)
    chart_points = [point for point in index_points if point["timestamp"] >= cutoff]
    st.line_chart({"Close": [point["close"] for point in chart_points]})

    breadth = overview["movers"]["breadth"]
    st.markdown("### Market breadth")
    breadth_columns = st.columns(3)
    breadth_columns[0].metric(
        "Advancers",
        breadth.get("advancers") if breadth.get("advancers") is not None else "N/A",
    )
    breadth_columns[1].metric(
        "Decliners",
        breadth.get("decliners") if breadth.get("decliners") is not None else "N/A",
    )
    breadth_columns[2].metric(
        "Unchanged",
        breadth.get("unchanged") if breadth.get("unchanged") is not None else "N/A",
    )

    st.markdown("### Market movers")
    mover_specs = (
        ("Top gainers", "gainers"),
        ("Top losers", "losers"),
        ("Most active", "active"),
    )
    mover_columns = st.columns(3)
    for column, (label, category) in zip(mover_columns, mover_specs):
        rows = [
            {
                "Stock": row["name"],
                "Ticker": row["ticker"],
                "Price": format_ratio(row["price"], "ratio"),
                "Change": format_percentage(row["change"]),
                "Volume": format_ratio(row["volume"], "compact"),
            }
            for row in overview["movers"][category][:5]
        ]
        column.markdown(f"#### {label}")
        column.dataframe(rows, hide_index=True, width="stretch")


sender_email = os.getenv("SENDER_EMAIL", "").strip()
sender_pwd = "".join(os.getenv("SENDER_PASSWORD", "").split())

# Web Scraping Helper
class StockRecommendation(BaseModel):
    stock_name: str = Field(description="The company or stock to watch")
    ticker: str = Field(
        description="The Yahoo Finance ticker, including .NS for Indian-listed stocks"
    )
    description: str = Field(description="A concise explanation based only on the supplied news headlines")

    @field_validator("stock_name", "ticker", "description")
    @classmethod
    def reject_placeholder(cls, value: str, info: ValidationInfo) -> str:
        value = value.strip()
        if not value or value.casefold() == "string":
            raise ValueError(f"Provide an actual {info.field_name}, not an empty value or placeholder.")
        return value


def scrape_financial_news(
    feeds: tuple[tuple[str, str], ...],
    market_terms: tuple[str, ...],
    fallback_url: str,
    fallback_source: str,
    broad_sources: tuple[str, ...] = (),
    required_link_sources: dict[str, str] | None = None,
) -> str:
    headers = {
        "User-Agent": "MarketShop/1.0 (financial headline reader)",
    }
    required_link_sources = required_link_sources or {}

    def is_relevant(source: str, title: str, link: str) -> bool:
        if source in broad_sources:
            return True
        if source in required_link_sources and required_link_sources[source] in link.lower():
            return True
        searchable = f"{title} {link}".casefold()
        return any(term in searchable for term in market_terms)

    def fetch_feed(feed: tuple[str, str]) -> list[str]:
        source, url = feed
        try:
            response = requests.get(url, headers=headers, timeout=8)
            response.raise_for_status()
            root = ElementTree.fromstring(response.content)
        except (requests.RequestException, ElementTree.ParseError):
            return []

        items = root.findall("./channel/item")
        source_headlines = []
        for item in items:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            if title and is_relevant(source, title, link):
                source_headlines.append(f"[{source}] {title}")
                if len(source_headlines) == 2:
                    break
        return source_headlines

    headlines = []
    seen_titles = set()
    with ThreadPoolExecutor(max_workers=len(feeds)) as executor:
        for source_headlines in executor.map(fetch_feed, feeds):
            for headline in source_headlines:
                title_key = " ".join(headline.split("] ", 1)[-1].casefold().split())
                if title_key not in seen_titles:
                    seen_titles.add(title_key)
                    headlines.append(headline)

    if headlines:
        return "\n".join(headlines)

    try:
        response = requests.get(
            fallback_url,
            headers=headers,
            timeout=8,
        )
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        fallback_headlines = [
            heading.get_text(" ", strip=True)
            for heading in soup.find_all(["h1", "h2", "h3"])
            if len(heading.get_text(strip=True)) > 15
        ][:3]
        return "\n".join(f"[{fallback_source}] {headline}" for headline in fallback_headlines) or "No news available."
    except requests.RequestException:
        return "No news available."


def scrape_indian_financial_news() -> str:
    feeds = (
        ("Mint", "https://www.livemint.com/rss/markets"),
        ("Economic Times", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms"),
        ("Business Standard", "https://www.business-standard.com/rss/markets-106.rss"),
        ("Hindu BusinessLine", "https://www.thehindubusinessline.com/markets/feeder/default.rss"),
        ("CNBC-TV18", "https://www.cnbctv18.com/commonfeeds/v1/cne/rss/market.xml"),
        ("NDTV Profit", "https://feeds.feedburner.com/ndtvprofit-latest"),
        ("Times of India", "https://timesofindia.indiatimes.com/rssfeeds/1898055.cms"),
        ("News18", "https://www.news18.com/commonfeeds/v1/eng/rss/business.xml"),
    )
    market_terms = (
        "market", "stock", "share", "sensex", "nifty", "ipo", "equity",
        "invest", "finance", "rupee", "earnings", "bank", "gold", "bond",
    )
    return scrape_financial_news(
        feeds,
        market_terms,
        "https://www.livemint.com/market/stock-market-news",
        "Mint",
        required_link_sources={"NDTV Profit": "/markets/", "News18": "/markets/"},
    )


def scrape_us_financial_news() -> str:
    feeds = (
        ("Google News", "https://news.google.com/rss/search?q=US+stock+market+when%3A1d&hl=en-US&gl=US&ceid=US%3Aen"),
        ("NYT Business", "https://rss.nytimes.com/services/xml/rss/nyt/Business.xml"),
        ("WSJ Markets", "https://feeds.a.dj.com/rss/RSSMarketsMain.xml"),
        ("MarketWatch", "https://www.marketwatch.com/rss/topstories"),
    )
    market_terms = (
        "market", "stock", "share", "nasdaq", "nyse", "s&p", "dow",
        "ipo", "equity", "invest", "finance", "earnings", "bank", "bond",
        "wall street", "dividend", "treasury", "fed",
    )
    return scrape_financial_news(
        feeds,
        market_terms,
        "https://www.marketwatch.com/",
        "MarketWatch",
        broad_sources=("Google News", "WSJ Markets"),
    )


def build_stock_agent(provider_name: str, market_name: str = "India"):
    if provider_name == "Sarvam":
        provider_api_key = os.getenv("SARVAM_API_KEY", "").strip()
        if not provider_api_key:
            return None, "SARVAM_API_KEY"
        model = OpenAIChatModel(
            "sarvam-105b",
            provider=OpenAIProvider(
                base_url="https://api.sarvam.ai/v1",
                api_key=provider_api_key,
            ),
        )
    elif provider_name == "Claude":
        provider_api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        if not provider_api_key:
            return None, "ANTHROPIC_API_KEY"
        claude_model_name = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5").strip()
        model = AnthropicModel(
            claude_model_name,
            provider=AnthropicProvider(api_key=provider_api_key),
        )
    elif provider_name == "Groq":
        provider_api_key = os.getenv("GROQ_API_KEY", "").strip()
        if not provider_api_key:
            return None, "GROQ_API_KEY"
        groq_model_name = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
        model = OpenAIChatModel(
            groq_model_name,
            provider=OpenAIProvider(
                base_url="https://api.groq.com/openai/v1",
                api_key=provider_api_key,
            ),
        )
    else:
        provider_api_key = os.getenv("GOOGLE_API_KEY", "").strip()
        if not provider_api_key:
            return None, "GOOGLE_API_KEY"
        gemini_model_name = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip()
        model = GoogleModel(
            gemini_model_name,
            provider=GoogleProvider(api_key=provider_api_key),
        )

    market_label = "Indian-listed" if market_name == "India" else "US-listed"
    return Agent(
        model,
        output_type=StockRecommendation,
        retries=1,
        instructions=(
            f"You are a {market_name} stock analyst. Return one {market_label} stock to watch and a concise "
            "description based only on the supplied financial-news headlines. Include the exact Yahoo Finance "
            "ticker for that stock; use the .NS suffix for Indian-listed stocks. Do not invent supporting news. "
            "If the headlines are insufficient, say so in the description. Return actual values, "
            "not placeholders such as 'string'."
        ),
    ), None


def generate_with_credit(database, user_id: str, stock_agent, headlines: str, market: str, provider: str):
    reservation = recommendation_quota.reserve(database, user_id)
    if reservation is None:
        raise RuntimeError("No recommendation keys are available. Please try again later.")
    try:
        with st.spinner(f"Analyzing headlines with {provider}..."):
            result = stock_agent.run_sync(
                f"Recommend one stock to watch based only on these headlines:\n{headlines}",
                model_settings={
                    "max_tokens": 4096 if provider == "Gemini" else 2048,
                    "timeout": 45,
                    "request_timeout": 45,
                },
                timeout=60,
            )
        recommendation = result.output.model_dump()
        recommendation["ticker"] = resolve_recommendation_ticker(
            recommendation["stock_name"], recommendation["ticker"], market
        )
        status = recommendation_quota.complete(database, user_id, reservation)
    except Exception as error:
        try:
            recommendation_quota.cancel(database, user_id, reservation)
        except (PyMongoError, RuntimeError) as release_error:
            raise RuntimeError(
                f"Recommendation failed: {error}. Could not release its key: {release_error}"
            ) from error
        raise
    return result, recommendation, status


def show_recommendation_quota(placeholder, status: recommendation_quota.QuotaStatus):
    message = f"Recommendation keys available: {status.available} of 3."
    if status.reset_at:
        message += f" Resets {status.reset_at:%d %b %Y at %H:%M} UTC."
    elif status.pending:
        message += " Keys in use will return if generation fails."
    placeholder.caption(message)


def show_delivery_notice(notice: tuple[str, str]):
    if notice[0] == "success":
        st.success(notice[1])
    else:
        st.error(notice[1])


@st.dialog("Generate a stock pick", width="small", dismissible=False)
def generation_dialog():
    if not st.session_state.get("auth_user"):
        st.session_state["recommendation_login_required"] = True
        st.session_state["active_dialog"] = "auth"
        st.rerun()

    user = st.session_state["auth_user"]
    try:
        database = get_qosh_database()
        verified_user = auth_sessions.load_user(database, st.session_state["auth_session_hash"])
        if verified_user is None or verified_user["id"] != user["id"]:
            st.session_state.pop("auth_user", None)
            st.session_state.pop("auth_session_hash", None)
            st.session_state["auth_logged_out"] = True
            st.session_state["recommendation_login_required"] = True
            st.session_state["active_dialog"] = "auth"
            clear_auth_from_browser()
            st.rerun()
        user = verified_user
        st.session_state["auth_user"] = user
        quota = recommendation_quota.get_status(database, user["id"])
    except (PyMongoError, RuntimeError) as error:
        st.error(f"Could not check recommendation keys: {error}")
        return

    if (
        st.session_state.get("closing_dialog", False)
        and not st.session_state.get("close_animation_started", False)
    ):
        st.session_state["close_animation_started"] = True
        render_dialog_close_animation("Stock Recommendation")
    render_minimize_control(
        "minimize_stock_recommendation",
        "Stock Recommendation",
    )
    quota_placeholder = st.empty()
    show_recommendation_quota(quota_placeholder, quota)
    delivery_notice = st.session_state.pop("recommendation_delivery_notice", None)
    if delivery_notice:
        show_delivery_notice(delivery_notice)
    email_options = st.container(horizontal=True)
    email_requested = email_options.checkbox("Email this recommendation")
    email_options.checkbox(
        "Send daily recommendation",
        disabled=True,
        help="Paid feature — coming soon.",
    )
    recipient_email = ""
    if email_requested:
        recipient_email = st.text_input(
            "Recipient email",
            value=st.session_state["auth_user"]["email"],
        ).strip()

    with st.form("generation_options"):
        market_options = ("India", "United States")
        selected_market = st.pills(
            "Market",
            market_options,
            default=st.session_state.get("selected_market", "India"),
            format_func=lambda market: "🇮🇳 India" if market == "India" else "🇺🇸 US",
            key="market_selector",
            selection_mode="single",
        )
        selected_provider = st.selectbox("AI model", ("Sarvam", "Claude", "Groq", "Gemini"))
        submitted = st.form_submit_button(
            f"Generate recommendation · 🔑 {quota.available}/3",
            key="generate_recommendation",
            type="primary",
            icon="✨",
            disabled=quota.available == 0,
        )

    if submitted:
        if email_requested and not recipient_email:
            st.error("Enter a recipient email to continue.")
        else:
            stock_agent, missing_key = build_stock_agent(selected_provider, selected_market)
            if stock_agent is None:
                st.error(f"Configure {missing_key} in the server environment or Streamlit Secrets.")
            else:
                with st.spinner("Fetching financial headlines..."):
                    if selected_market == "United States":
                        headlines = scrape_us_financial_news()
                    else:
                        headlines = scrape_indian_financial_news()

                if headlines == "No news available." or headlines.startswith("Error scraping:"):
                    st.error(f"Could not fetch financial headlines: {headlines}")
                else:
                    try:
                        result, recommendation, quota = generate_with_credit(
                            database, user["id"], stock_agent, headlines, selected_market, selected_provider
                        )
                        show_recommendation_quota(quota_placeholder, quota)
                        st.session_state["recommendation"] = recommendation
                        st.session_state["selected_provider"] = selected_provider
                        st.session_state["selected_market"] = selected_market
                        st.session_state["recommendation_market"] = selected_market
                        delivery_notice = None
                        if email_requested:
                            if not sender_email or not sender_pwd:
                                delivery_notice = ("error", "Email delivery is not fully configured.")
                            else:
                                with st.spinner("Sending Email Report..."):
                                    message = MIMEMultipart()
                                    message["From"] = sender_email
                                    message["To"] = recipient_email
                                    message["Subject"] = f"Daily {selected_market} Stock Advisory Recommendation"
                                    body = f"""\
Hello,

Market: {selected_market}
Stock: {result.output.stock_name}
Ticker: {recommendation["ticker"]}
Why it is on the watchlist: {result.output.description}

Best regards,
Your Financial Assistant Agent
"""
                                    message.attach(MIMEText(body, "plain"))
                                    try:
                                        context = ssl.create_default_context()
                                        with smtplib.SMTP("smtp.gmail.com", 587, timeout=15) as server:
                                            server.ehlo()
                                            server.starttls(context=context)
                                            server.ehlo()
                                            server.login(sender_email, sender_pwd)
                                            server.sendmail(sender_email, recipient_email, message.as_string())
                                        delivery_notice = (
                                            "success", f"Gmail accepted the email for delivery to {recipient_email}."
                                        )
                                    except Exception as e:
                                        delivery_notice = ("error", f"Failed to send email. Error: {e}")
                        if delivery_notice:
                            st.session_state["recommendation_delivery_notice"] = delivery_notice
                        st.rerun()
                    except UnexpectedModelBehavior:
                        st.error(
                            "The AI model could not produce a valid recommendation. "
                            "Try again or choose another AI model. No recommendation key was used."
                        )
                    except RuntimeError as error:
                        st.error(str(error))
                    except Exception as e:
                        st.error(f"Error generating recommendation: {e}")

    recommendation = st.session_state.get("recommendation")
    recommendation_market = st.session_state.get("recommendation_market")
    if (
        recommendation_market == selected_market
        and isinstance(recommendation, dict)
        and isinstance(recommendation.get("stock_name"), str)
        and isinstance(recommendation.get("description"), str)
    ):
        st.divider()
        st.markdown('<div class="on-air-label">Stock pick</div>', unsafe_allow_html=True)
        try:
            ticker = resolve_recommendation_ticker(
                recommendation["stock_name"],
                recommendation.get("ticker", ""),
                selected_market,
            )
        except RuntimeError as error:
            ticker = ""
            ticker_error = str(error)
        else:
            ticker_error = None
            recommendation["ticker"] = ticker
        logo_url = company_logo_url(
            recommendation["stock_name"],
            ticker if isinstance(ticker, str) else "",
        )
        st.markdown(
            (
                '<div class="stock-identity">'
                f'<img src="{logo_url}" alt="{escape(recommendation["stock_name"])} logo">'
                f'<span>{escape(recommendation["stock_name"])}</span>'
                "</div>"
            ),
            unsafe_allow_html=True,
        )
        st.markdown("**Why it made the rotation**")
        st.write(recommendation["description"])

        if ticker_error:
            st.warning(ticker_error)
        if isinstance(ticker, str) and ticker.strip():
            st.markdown("**Historical performance**")
            st.caption(f"Yahoo Finance ticker: {ticker}")
            try:
                history = fetch_historical_prices(ticker.strip())
                points = history["points"]
                chart_points = points[-252:]
                period_return = (
                    (chart_points[-1]["close"] / chart_points[0]["close"] - 1) * 100
                    if len(chart_points) >= 2 and chart_points[0]["close"] != 0
                    else None
                )
                currency_symbol = {"USD": "$", "INR": "₹"}.get(history["currency"], "")
                metric_columns = st.columns(2)
                metric_columns[0].metric(
                    "Latest close",
                    f"{currency_symbol}{points[-1]['close']:,.2f}",
                )
                metric_columns[1].metric(
                    "1Y return",
                    format_percentage(period_return),
                )
                st.line_chart({"Close": [point["close"] for point in chart_points]})
            except RuntimeError as error:
                st.error(str(error))


if generate_clicked:
    if st.session_state.get("auth_user"):
        st.session_state["active_dialog"] = "generation"
    else:
        st.session_state["recommendation_login_required"] = True
        st.session_state["active_dialog"] = "auth"
elif screener_clicked:
    st.session_state["active_dialog"] = "screener"
elif overview_clicked:
    st.session_state["active_dialog"] = "overview"
elif comparison_clicked:
    st.session_state["active_dialog"] = "comparison"
active_dialog = st.session_state.get("active_dialog")
if active_dialog == "generation":
    if st.session_state.get("auth_user"):
        generation_dialog()
    else:
        st.session_state["recommendation_login_required"] = True
        st.session_state["active_dialog"] = "auth"
        auth_dialog()
elif active_dialog == "screener":
    company_screener_dialog()
elif active_dialog == "overview":
    market_overview_dialog()
elif active_dialog == "comparison":
    stock_comparison_dialog()
elif active_dialog == "profile":
    profile_dialog()
elif active_dialog == "auth":
    auth_dialog()
