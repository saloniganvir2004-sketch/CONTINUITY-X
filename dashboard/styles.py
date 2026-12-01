"""Custom enterprise dark-theme styling for CONTINUITY-X Command Center."""

CUSTOM_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;600&display=swap');

html, body, [class*="css"] {
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
}

.stApp {
    background: linear-gradient(180deg, #070B14 0%, #0B1220 100%);
    color: #E2E8F0;
}

section[data-testid="stSidebar"] {
    background: #090E1A;
    border-right: 1px solid #1E293B;
}

.cx-header {
    background: linear-gradient(135deg, #0F172A 0%, #131F38 100%);
    border: 1px solid #1E293B;
    border-left: 4px solid #38BDF8;
    border-radius: 10px;
    padding: 16px 20px;
    margin-bottom: 18px;
}

.cx-title {
    font-size: 1.45rem;
    font-weight: 700;
    color: #F8FAFC;
    letter-spacing: 0.02em;
    margin: 0;
}

.cx-subtitle {
    font-size: 0.85rem;
    color: #94A3B8;
    margin-top: 4px;
}

.cx-kpi {
    background: #0F172A;
    border: 1px solid #1E293B;
    border-radius: 10px;
    padding: 14px 16px;
}

.cx-kpi-label {
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: #94A3B8;
    margin-bottom: 6px;
}

.cx-kpi-value {
    font-family: 'JetBrains Mono', monospace;
    font-size: 1.45rem;
    font-weight: 700;
    color: #F8FAFC;
}

.cx-badge-ok {
    display: inline-block;
    padding: 3px 10px;
    border-radius: 999px;
    font-size: 0.75rem;
    font-weight: 600;
    background: rgba(16, 185, 129, 0.15);
    color: #34D399;
    border: 1px solid rgba(16, 185, 129, 0.35);
}

.cx-badge-warn {
    display: inline-block;
    padding: 3px 10px;
    border-radius: 999px;
    font-size: 0.75rem;
    font-weight: 600;
    background: rgba(245, 158, 11, 0.15);
    color: #FBBF24;
    border: 1px solid rgba(245, 158, 11, 0.35);
}

.cx-badge-crit {
    display: inline-block;
    padding: 3px 10px;
    border-radius: 999px;
    font-size: 0.75rem;
    font-weight: 600;
    background: rgba(239, 68, 68, 0.15);
    color: #F87171;
    border: 1px solid rgba(239, 68, 68, 0.35);
}

.cx-banner-local {
    background: rgba(56, 189, 248, 0.08);
    border: 1px solid rgba(56, 189, 248, 0.28);
    border-radius: 8px;
    padding: 10px 14px;
    font-size: 0.82rem;
    color: #BAE6FD;
    margin-bottom: 14px;
}

#MainMenu {visibility: hidden;}
footer {visibility: hidden;}
</style>
"""
