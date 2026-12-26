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
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from urllib.parse import quote
from pydantic import BaseModel, Field
from xml.etree import ElementTree
from pydantic_ai import Agent
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.providers.google import GoogleProvider
from pydantic_ai.providers.openai import OpenAIProvider
from dotenv import load_dotenv

# Load variables from .env file
load_dotenv()
market_background = base64.b64encode(
    (Path(__file__).resolve().parent / "assets" / "new_bg.png").read_bytes()
).decode("ascii")

# Page Configuration
st.set_page_config(page_title="The Market Shop", page_icon="📻", layout="wide")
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
    .big-bull-wordmark {
        position: absolute;
        top: 31%;
        left: 24.5%;
        z-index: 1;
        margin: 0;
        color: #fff8dc;
        font-family: "Arial Black", "Helvetica Neue", Arial, sans-serif;
        font-size: clamp(3.2rem, 13vw, 12rem);
        font-weight: 900;
        font-style: normal;
        line-height: 0.9;
        letter-spacing: -0.065em;
        white-space: nowrap;
        text-shadow:
            0 3px 0 rgba(79, 48, 29, 0.58),
            0 8px 24px rgba(0, 0, 0, 0.42);
        pointer-events: none;
    }
    .st-key-market_hero [data-testid="stElementContainer"]:has(.big-bull-wordmark) {
        position: static;
    }
    .st-key-hero_actions,
    .st-key-hero_actions_second {
        position: absolute;
        top: 62%;
        left: 50%;
        width: 100vw;
        transform: translateX(-50%);
        z-index: 2;
        display: flex;
        flex-direction: row;
        justify-content: center;
        flex-wrap: nowrap;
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
    }
    .st-key-about_button {
        position: fixed;
        top: 16px;
        right: 250px;
        z-index: 1000000;
    }
    .st-key-faq_button {
        position: fixed;
        top: 16px;
        right: 340px;
        z-index: 1000000;
    }
    .st-key-support_us button {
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
        font: 600 0 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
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
        display: none;
    }
    .st-key-online_users button::before {
        content: "🟢";
        font-size: 11px;
        line-height: 1;
        animation: online-dot-pulse 1.6s ease-in-out infinite;
    }
    .st-key-online_users button::after {
        content: "1 online";
        font-size: 11.5px;
        font-weight: 600;
        line-height: 1;
    }
    @keyframes online-dot-pulse {
        0%, 100% { opacity: 1; transform: scale(1); }
        50% { opacity: 0.65; transform: scale(0.85); }
    }
    .st-key-support_us button > div,
    .st-key-support_us button > div > span,
    .st-key-support_us button > div > span > span,
    .st-key-support_us button [data-testid="stMarkdownContainer"] {
        display: contents !important;
        white-space: nowrap;
    }
    .st-key-support_us button p {
        display: none;
    }
    .st-key-support_us button::before {
        content: "❤️";
        font-size: 12px;
        line-height: 1;
        animation: support-heart-pulse 1.6s ease-in-out infinite;
    }
    .st-key-support_us button::after {
        content: "Support us";
        font-size: 11.5px;
        font-weight: 600;
        line-height: 1;
    }
    .st-key-disclaimer_button button,
    .st-key-about_button button,
    .st-key-faq_button button {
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
    .st-key-disclaimer_button button p,
    .st-key-about_button button p,
    .st-key-faq_button button p {
        display: none;
    }
    .st-key-disclaimer_button button::before {
        content: "⚠️";
        font-size: 12px;
        line-height: 1;
        margin-right: 6px;
    }
    .st-key-disclaimer_button button::after {
        content: "Disclaimer";
        font-size: 11.5px;
        font-weight: 600;
        line-height: 1;
    }
    .st-key-support_us button:hover,
    .st-key-disclaimer_button button:hover,
    .st-key-about_button button:hover,
    .st-key-faq_button button:hover {
        border-color: rgba(251, 191, 36, 0.5) !important;
        color: #fde68a !important;
        transform: translateY(-1px) !important;
    }
    .st-key-about_button button::after {
        content: "ℹ️ About";
        font-size: 11.5px;
        font-weight: 600;
        line-height: 1;
    }
    .st-key-faq_button button::after {
        content: "❓ FAQ";
        font-size: 11.5px;
        font-weight: 600;
        line-height: 1;
    }
    .st-key-about_button button:disabled,
    .st-key-faq_button button:disabled {
        cursor: not-allowed;
        opacity: 1;
        color: rgba(255, 255, 255, 0.92);
        border-color: rgba(255, 255, 255, 0.32);
        background: rgba(18, 8, 6, 0.78);
        filter: none;
    }
    .st-key-about_button button:disabled p,
    .st-key-faq_button button:disabled p {
        display: none;
    }
    @keyframes support-heart-pulse {
        0%, 100% { transform: scale(1); }
        50% { transform: scale(1.12); }
    }
    .st-key-minimize_stock_recommendation button,
    .st-key-minimize_company_screener button,
    .st-key-minimize_market_overview button,
    .st-key-minimize_stock_comparison button,
    .st-key-minimize_support button,
    .st-key-minimize_disclaimer button {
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
    .st-key-minimize_support,
    .st-key-minimize_disclaimer {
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
    .st-key-minimize_support button:hover,
    .st-key-minimize_disclaimer button:hover {
        filter: brightness(1.08);
        transform: scale(1.08);
    }
    .st-key-support_dialog_content,
    .st-key-support_dialog_content [data-testid="stMarkdownContainer"],
    .st-key-support_dialog_content [data-testid="stCaptionContainer"] {
        text-align: center;
    }
    .st-key-support_dialog_content {
        align-items: center !important;
    }
    .st-key-support_dialog_content [data-testid="stImage"] img {
        display: block;
        margin: 0 auto;
    }
    .st-key-support_dialog_content [data-testid="stDownloadButton"] {
        display: flex;
        justify-content: center;
    }
    .st-key-support_dialog_content [data-testid="stDownloadButton"] button {
        margin: 0 auto;
    }
    @media (max-width: 640px) {
        .st-key-hero_actions { top: 68%; gap: 0.55rem; }
        .st-key-hero_actions_second { top: 78%; gap: 0.55rem; }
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
    }
    @media (max-width: 800px) {
        .st-key-hero_actions,
        .st-key-hero_actions_second {
            gap: 0.55rem;
        }
        .st-key-hero_actions div[data-testid="stButton"] > button,
        .st-key-hero_actions_second div[data-testid="stButton"] > button {
            padding: 0.2rem 0.85rem;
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
    </style>
    """.replace("__MARKET_BACKGROUND__", market_background),
    unsafe_allow_html=True,
)

with st.container(key="market_hero"):
    st.markdown('<div class="big-bull-wordmark">Big Bull</div>', unsafe_allow_html=True)
    with st.container(key="hero_actions", horizontal=True):
        generate_clicked = st.button("Stock Recommendation", type="primary")
        screener_clicked = st.button("Stock Screener", type="primary")
        overview_clicked = st.button("Market Overview", type="primary")
        comparison_clicked = st.button("Stock Comparison", type="primary")
    with st.container(key="hero_actions_second", horizontal=True):
        ai_stocks_clicked = st.button(
            "AI Stocks Q&A",
            key="ai_stocks_qa",
            disabled=True,
            help="Paid Feature - Coming Soon",
        )
        industry_screener_clicked = st.button(
            "Industry Screener",
            key="industry_screener",
            disabled=True,
            help="Paid Feature - Coming Soon",
        )
        market_heatmap_clicked = st.button(
            "Market Heatmap",
            key="market_heatmap",
            disabled=True,
            help="Paid Feature - Coming Soon",
        )
        watchlist_clicked = st.button(
            "Personal Watchlist",
            key="personal_watchlist",
            disabled=True,
            help="Paid Feature - Coming Soon",
        )

online_users = st.button(
    "1 online",
    key="online_users",
    disabled=True,
)
disclaimer_clicked = st.button(
    "⚠️ Disclaimer",
    key="disclaimer_button",
)
about_clicked = st.button(
    "About",
    key="about_button",
    disabled=True,
    help="To be implemented",
)
faq_clicked = st.button(
    "FAQ",
    key="faq_button",
    disabled=True,
    help="To be implemented",
)
support_clicked = st.button(
    "Support us",
    key="support_us",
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
    target_label_json = target_label.replace("\\", "\\\\").replace('"', '\\"')
    st.html(
        f"""
        <script>
        (() => {{
            const root = window.parent.document;
            const dialog = root.querySelector('[data-testid="stDialog"]');
            const target = Array.from(root.querySelectorAll('[data-testid="stButton"] button'))
                .find(button => button.textContent.trim().includes("{target_label_json}"));
            if (!dialog || !target) return;
            dialog.getAnimations().forEach(animation => animation.cancel());
            dialog.style.animation = "none";
            dialog.style.transform = "translateY(0) scale(1)";
            dialog.style.opacity = "1";
            dialog.style.filter = "none";
            dialog.style.transformOrigin = "50% 50%";
            const dialogRect = dialog.getBoundingClientRect();
            const targetRect = target.getBoundingClientRect();
            const dx = targetRect.left + targetRect.width / 2 - (dialogRect.left + dialogRect.width / 2);
            const dy = targetRect.top + targetRect.height / 2 - (dialogRect.top + dialogRect.height / 2);
            const below = dy > 0;
            const full = 'polygon(0 0,100% 0,100% 100%,0 100%)';
            const funnel = below
                ? 'polygon(0 0,100% 0,62% 100%,38% 100%)'
                : 'polygon(38% 0,62% 0,100% 100%,0 100%)';
            const tiny = below
                ? 'polygon(35% 0,65% 0,52% 100%,48% 100%)'
                : 'polygon(48% 0,52% 0,65% 100%,35% 100%)';
            const frames = [
                {{
                    transform: `translate(${{dx}}px,${{dy}}px) scale(.08,.04)`,
                    clipPath: tiny,
                    opacity: 0.6,
                    offset: 0,
                }},
                {{
                    transform: `translate(${{dx * .55}}px,${{dy * .55}}px) scale(.45,.35) skewX(${{below ? -6 : 6}}deg)`,
                    clipPath: funnel,
                    opacity: 1,
                    offset: .45,
                }},
                {{
                    transform: `translate(${{dx * .12}}px,${{dy * .12}}px) scale(.9,.9)`,
                    clipPath: funnel,
                    opacity: 1,
                    offset: .8,
                }},
                {{
                    transform: 'translate(0,0) scale(1,1)',
                    clipPath: full,
                    opacity: 1,
                    offset: 1,
                }},
            ];
            dialog.animate(frames, {{
                duration: 550,
                easing: 'cubic-bezier(.4,0,.2,1)',
                direction: 'reverse',
                fill: 'both',
            }});
        }})();
        </script>
        """,
        unsafe_allow_javascript=True,
    )
    time.sleep(0.75)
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


@st.dialog("Support Big Bull", width="small", dismissible=False)
def support_dialog():
    if (
        st.session_state.get("closing_dialog", False)
        and not st.session_state.get("close_animation_started", False)
    ):
        st.session_state["close_animation_started"] = True
        render_dialog_close_animation("Support us")
    render_minimize_control(
        "minimize_support",
        "Support us",
    )
    with st.container(key="support_dialog_content"):
        st.markdown("### Support Big Bull")
        st.write(
            "Help keep Big Bull running smoothly. You can support the project with "
            "any amount using the QR code below."
        )
        qr_path = Path(__file__).resolve().parent / "assets" / "qr.jpg"
        st.image(qr_path, width=280)
        st.download_button(
            "Download QR Code",
            data=qr_path.read_bytes(),
            file_name="big-bull-support-qr.jpg",
            mime="image/jpeg",
            type="primary",
        )
        st.caption("Save it and scan with any UPI app.")


@st.dialog("Disclaimer", width="small", dismissible=False)
def disclaimer_dialog():
        if (
            st.session_state.get("closing_dialog", False)
            and not st.session_state.get("close_animation_started", False)
        ):
            st.session_state["close_animation_started"] = True
            render_dialog_close_animation("Disclaimer")
        render_minimize_control(
            "minimize_disclaimer",
            "Disclaimer",
        )
        st.markdown("### Disclaimer")
        st.write(
            "big-bull.streamlit.app is not a SEBI-regulated entity. The recommendations, "
            "screener data, charts, ratios, and news analysis are for informational purposes "
            "only and do not constitute investment advice."
        )
        st.write(
            "Please conduct your own research and consult a SEBI-registered adviser before "
            "making investment decisions."
        )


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
        instructions=(
            f"You are a {market_name} stock analyst. Return one {market_label} stock to watch and a concise "
            "description based only on the supplied financial-news headlines. Include the exact Yahoo Finance "
            "ticker for that stock; use the .NS suffix for Indian-listed stocks. Do not invent supporting news. "
            "If the headlines are insufficient, say so in the description."
        ),
    ), None


@st.dialog("Generate a stock pick", width="small", dismissible=False)
def generation_dialog():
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
            value=st.session_state.get("recipient_email", os.getenv("RECIPIENT_EMAIL", "")),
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
        submitted = st.form_submit_button("Generate recommendation", type="primary")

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
                        with st.spinner(f"Analyzing headlines with {selected_provider}..."):
                            result = stock_agent.run_sync(
                                f"Recommend one stock to watch based only on these headlines:\n{headlines}",
                                model_settings={
                                    "max_tokens": 4096 if selected_provider == "Gemini" else 2048,
                                    "timeout": 45,
                                    "request_timeout": 45,
                                },
                                timeout=60,
                            )
                        st.session_state["recommendation"] = result.output.model_dump()
                        st.session_state["selected_provider"] = selected_provider
                        st.session_state["selected_market"] = selected_market
                        st.session_state["recommendation_market"] = selected_market
                        if email_requested:
                            st.session_state["recipient_email"] = recipient_email
                            if not sender_email or not sender_pwd:
                                st.error("Email delivery is not fully configured.")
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
Ticker: {result.output.ticker}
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
                                        st.success(
                                            f"Gmail accepted the email for delivery to {recipient_email}."
                                        )
                                    except Exception as e:
                                        st.error(f"Failed to send email. Error: {e}")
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
        ticker = recommendation.get("ticker")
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
    st.session_state["active_dialog"] = "generation"
elif screener_clicked:
    st.session_state["active_dialog"] = "screener"
elif overview_clicked:
    st.session_state["active_dialog"] = "overview"
elif comparison_clicked:
    st.session_state["active_dialog"] = "comparison"
elif support_clicked:
    st.session_state["active_dialog"] = "support"
elif disclaimer_clicked:
    st.session_state["active_dialog"] = "disclaimer"

active_dialog = st.session_state.get("active_dialog")
if active_dialog == "generation":
    generation_dialog()
elif active_dialog == "screener":
    company_screener_dialog()
elif active_dialog == "overview":
    market_overview_dialog()
elif active_dialog == "comparison":
    stock_comparison_dialog()
elif active_dialog == "support":
    support_dialog()
elif active_dialog == "disclaimer":
    disclaimer_dialog()
